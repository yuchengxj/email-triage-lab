from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from backend.assistant_store import AssistantStore
from backend.config import get_settings
from backend.drafter import EmailDrafter
from backend.gmail_client import EmailDetail, GmailClientError, build_gmail_client
from backend.llm_client import LLMClient, LLMClientError


class RefineRequest(BaseModel):
    draft: str
    instruction: str


class SaveDraftRequest(BaseModel):
    subject: str
    body_text: str
    to: list[str]
    thread_id: str
    in_reply_to: str | None = None
    references: str | None = None


settings = get_settings()
gmail_client = build_gmail_client(
    provider=settings.gmail_provider,
    user_id=settings.gmail_user_id,
    gws_command=settings.gws_command,
    credentials_file=str(settings.gws_credentials_file) if settings.gws_credentials_file else None,
)
llm_client = LLMClient(
    base_url=settings.llm_base_url,
    api_key=settings.llm_api_key,
    model=settings.llm_model,
)
drafter = EmailDrafter(llm_client=llm_client)
assistant_store = AssistantStore(cache_dir=Path(__file__).resolve().parents[1] / 'cache')


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await llm_client.close()


app = FastAPI(title='EmailAgent API', lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=['*', settings.frontend_origin],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

FRONTEND_DIR = Path(__file__).resolve().parents[1] / 'frontend'
EXTENSION_DIR = Path(__file__).resolve().parents[1] / 'extension'

if FRONTEND_DIR.exists():
    app.mount('/frontend', StaticFiles(directory=FRONTEND_DIR), name='frontend')

if EXTENSION_DIR.exists():
    app.mount('/extension', StaticFiles(directory=EXTENSION_DIR), name='extension')


async def _load_style_samples() -> list[dict[str, Any]]:
    sent_samples = await run_in_threadpool(gmail_client.list_sent_messages, settings.sent_style_sample_limit)
    reply_memories = await run_in_threadpool(assistant_store.list_reply_memories, settings.sent_style_sample_limit)
    memory_samples = [
        {
            'id': item['email_id'],
            'thread_id': item['thread_id'],
            'subject': item['final_subject'],
            'sender': item['incoming_sender'],
            'body_text': item['final_reply'],
            'snippet': item['incoming_summary'],
        }
        for item in reply_memories
    ]
    return sent_samples + memory_samples


async def _find_email_by_thread_id(thread_id: str) -> EmailDetail:
    try:
        emails = await run_in_threadpool(gmail_client.list_inbox_emails, 100)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    target = next((email for email in emails if email.thread_id == thread_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f'Thread not found in cached inbox: {thread_id}')

    try:
        return await run_in_threadpool(gmail_client.get_email, target.id)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _build_or_load_assistant(email: EmailDetail) -> dict[str, Any]:
    cached = await run_in_threadpool(assistant_store.get_artifact, email.id)
    if cached:
        return {
            'email': email.to_dict(),
            'summary': cached['summary'],
            'draft': cached['draft'],
            'style_guide': cached['style_guide'],
            'cached': True,
            'updated_at': cached.get('updated_at'),
        }

    try:
        style_samples = await _load_style_samples()
        style_guide = await drafter.build_style_guide(style_samples)
        summary = await drafter.summarize_email(email)
        draft = await drafter.generate_draft(email, style_guide)
    except (LLMClientError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    artifact = await run_in_threadpool(
        assistant_store.save_artifact,
        email,
        summary=summary,
        draft=draft,
        style_guide=style_guide,
    )
    return {
        'email': email.to_dict(),
        'summary': artifact['summary'],
        'draft': artifact['draft'],
        'style_guide': artifact['style_guide'],
        'cached': False,
        'updated_at': artifact.get('updated_at'),
    }


@app.get('/health')
async def health() -> dict[str, str]:
    return {
        'status': 'ok',
        'gmail_provider': settings.gmail_provider,
        'gws_command': settings.gws_command,
        'llm_base_url': settings.llm_base_url,
    }


@app.get('/')
async def home() -> FileResponse:
    return FileResponse(FRONTEND_DIR / 'index.html')


@app.get('/emails')
async def list_emails(limit: int = 20) -> list[dict[str, Any]]:
    try:
        emails = await run_in_threadpool(gmail_client.list_inbox_emails, limit)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [email.to_dict() if hasattr(email, 'to_dict') else email.__dict__ for email in emails]


@app.get('/emails/{message_id}')
async def get_email(message_id: str) -> dict[str, Any]:
    try:
        email = await run_in_threadpool(gmail_client.get_email, message_id)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return email.to_dict()


@app.get('/threads/{thread_id}/assistant')
async def get_thread_assistant(thread_id: str) -> dict[str, Any]:
    email = await _find_email_by_thread_id(thread_id)
    return await _build_or_load_assistant(email)


@app.post('/emails/{message_id}/draft')
async def create_draft(message_id: str) -> dict[str, Any]:
    try:
        email = await run_in_threadpool(gmail_client.get_email, message_id)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return await _build_or_load_assistant(email)


@app.post('/emails/{message_id}/refine')
async def refine_draft(message_id: str, payload: RefineRequest) -> dict[str, Any]:
    try:
        email = await run_in_threadpool(gmail_client.get_email, message_id)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        refined = await drafter.refine_draft(
            email=email,
            current_draft=payload.draft,
            instruction=payload.instruction,
        )
    except (LLMClientError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    await run_in_threadpool(assistant_store.update_draft, email.id, refined)
    return {'email': email.to_dict(), 'draft': refined}


@app.post('/emails/{message_id}/save')
async def save_draft(message_id: str, payload: SaveDraftRequest) -> dict[str, Any]:
    try:
        email = await run_in_threadpool(gmail_client.get_email, message_id)
        result = await run_in_threadpool(
            gmail_client.save_draft,
            payload.thread_id,
            payload.to,
            payload.subject,
            payload.body_text,
            payload.in_reply_to,
            payload.references,
        )
        await run_in_threadpool(assistant_store.record_reply_memory, email, payload.subject, payload.body_text)
    except GmailClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {'message_id': message_id, 'result': result}
