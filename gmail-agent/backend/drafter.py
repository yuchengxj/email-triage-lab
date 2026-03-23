from __future__ import annotations

import json
import re
from typing import Any, TYPE_CHECKING

from backend.gmail_client import EmailDetail

if TYPE_CHECKING:
    from backend.llm_client import LLMClient


STYLE_PROMPT = """\
You are analyzing a user's sent emails to infer their reply style.
Return JSON with keys:
- style_summary: concise description of tone and structure
- signature: likely closing/signature
- dos: list of preferred style patterns
- donts: list of patterns to avoid
"""


SUMMARY_PROMPT = """\
You are summarizing an incoming email for the mailbox owner.
Return JSON with keys:
- summary: 2-4 sentences summarizing the core message
- action_items: list of concrete asks or follow-ups
- tone: short phrase describing the sender's tone
"""


DRAFT_PROMPT = """\
You are an email drafting assistant.

Sender style guide:
{style_guide}

Incoming email:
Subject: {subject}
From: {sender}
Body:
{body}

Return JSON with keys:
- subject
- reply_text
- rationale
"""


REFINE_PROMPT = """\
Revise the draft based on the user's instruction.

Original email:
Subject: {subject}
From: {sender}
Body:
{body}

Current draft:
{draft}

User instruction:
{instruction}

Return JSON with keys:
- subject
- reply_text
- rationale
"""


class EmailDrafter:
    def __init__(self, llm_client: "LLMClient"):
        self.llm_client = llm_client

    async def build_style_guide(self, sent_samples: list[dict[str, Any]]) -> dict[str, Any]:
        if not sent_samples:
            return {
                "style_summary": "Clear, polite, concise replies with a professional tone.",
                "signature": "Best",
                "dos": ["Acknowledge the request", "Answer directly", "End with a brief close"],
                "donts": ["Over-explain", "Sound overly casual"],
            }
        messages = [
            {"role": "system", "content": STYLE_PROMPT},
            {"role": "user", "content": json.dumps(sent_samples, ensure_ascii=False)},
        ]
        data = await self.llm_client.chat(messages)
        content = data["choices"][0]["message"]["content"]
        return self._parse_json_content(content)

    async def summarize_email(self, email: EmailDetail) -> dict[str, Any]:
        body = email.body_text_clean or email.body_text or email.snippet
        if self._use_mock_llm():
            summary_lines = [line.strip() for line in body.splitlines() if line.strip()]
            summary_text = " ".join(summary_lines[:3])[:400] or email.snippet or "No summary available."
            return {
                "summary": summary_text,
                "action_items": self._extract_action_items(body),
                "tone": "professional and direct",
            }
        messages = [
            {"role": "system", "content": SUMMARY_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "subject": email.subject,
                        "sender": email.sender,
                        "body": body,
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        data = await self.llm_client.chat(messages)
        content = data["choices"][0]["message"]["content"]
        return self._parse_json_content(content)

    async def generate_draft(self, email: EmailDetail, style_guide: dict[str, Any]) -> dict[str, Any]:
        if self._use_mock_llm():
            return {
                "subject": f"Re: {email.subject}",
                "reply_text": (
                    f"Hi,\n\nThanks for the note. I reviewed your message and drafted a response based on the current context. "
                    f"I can share a concise update and next steps shortly.\n\nBest,\nZhen"
                ),
                "rationale": "Mock draft generated locally because no real LLM endpoint is configured.",
            }
        messages = [
            {
                "role": "system",
                "content": "Draft a reply that is clear, helpful, and aligned with the user's writing style.",
            },
            {
                "role": "user",
                "content": DRAFT_PROMPT.format(
                    style_guide=json.dumps(style_guide, ensure_ascii=False, indent=2),
                    subject=email.subject,
                    sender=email.sender,
                    body=email.body_text_clean or email.body_text,
                ),
            },
        ]
        data = await self.llm_client.chat(messages)
        content = data["choices"][0]["message"]["content"]
        return self._parse_json_content(content)

    async def refine_draft(
        self,
        email: EmailDetail,
        current_draft: str,
        instruction: str,
    ) -> dict[str, Any]:
        if self._use_mock_llm():
            return {
                "subject": f"Re: {email.subject}",
                "reply_text": f"{current_draft}\n\n[Refined with instruction: {instruction}]",
                "rationale": "Mock refinement generated locally because no real LLM endpoint is configured.",
            }
        messages = [
            {
                "role": "system",
                "content": "Refine the email draft while preserving factual accuracy and thread context.",
            },
            {
                "role": "user",
                "content": REFINE_PROMPT.format(
                    subject=email.subject,
                    sender=email.sender,
                    body=email.body_text_clean or email.body_text,
                    draft=current_draft,
                    instruction=instruction,
                ),
            },
        ]
        data = await self.llm_client.chat(messages)
        content = data["choices"][0]["message"]["content"]
        return self._parse_json_content(content)

    def _extract_action_items(self, body: str) -> list[str]:
        items = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if '?' in stripped or stripped.lower().startswith(('please', 'could you', 'can you', 'let me know')):
                items.append(stripped[:160])
            if len(items) >= 3:
                break
        return items

    def _parse_json_content(self, content: str | None) -> dict[str, Any]:
        if not content:
            raise ValueError("LLM returned an empty response.")

        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)

        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"LLM returned invalid JSON: {text[:400]}") from exc

    def _use_mock_llm(self) -> bool:
        base_url = getattr(self.llm_client, "base_url", "")
        return base_url.rstrip("/") in {"mock", "demo", "http://mock-llm"}
