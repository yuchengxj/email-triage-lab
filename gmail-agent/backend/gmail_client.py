from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from email.message import EmailMessage
from html import unescape
from pathlib import Path
from typing import Any


class GmailClientError(RuntimeError):
    """Raised when the Gmail backend cannot fulfill a request."""


MARKETING_PATTERNS = [
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"(?im)^\s*(view in browser|unsubscribe|privacy policy|manage preferences|download now|free download)\b.*$"),
    re.compile(r"(?im)^\s*(homepage|products|console|help)\s*$"),
    re.compile(r"(?im)^\s*[-*_]{2,}\s*$"),
]
CSS_LINE_PATTERNS = [
    re.compile(r"^[.#]?[a-zA-Z0-9_-]+\s*\{$"),
    re.compile(r"^[a-z-]+\s*:\s*[^:;]+;?$", re.IGNORECASE),
    re.compile(r"^@media\b", re.IGNORECASE),
    re.compile(r"^\}$"),
]


def clean_email_text(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"<https?://[^>]+>", " ", text)
    text = re.sub(r"\bhttps?://\S+", " ", text)
    text = re.sub(r"\bwww\.\S+", " ", text)
    text = re.sub(r"(?im)^>.*$", "", text)

    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if any(pattern.match(line) for pattern in MARKETING_PATTERNS):
            continue
        if any(pattern.match(line) for pattern in CSS_LINE_PATTERNS):
            continue
        if line.count('{') + line.count('}') >= 2:
            continue
        if len(line) > 180 and line.count(" ") < 4:
            continue
        if sum(ch in "<>[]{}|=_" for ch in line) > max(8, len(line) // 5):
            continue
        lines.append(line)

    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def looks_like_css_blob(text: str) -> bool:
    head = "\n".join(text.splitlines()[:40]).lower()
    css_signals = ["margin:", "padding:", "font-size:", "background-color:", "display:", "width:", "height:", "text-decoration:"]
    return sum(signal in head for signal in css_signals) >= 3


def is_marketing_like(text: str) -> bool:
    lower = text.lower()
    signals = [
        "unsubscribe",
        "view in browser",
        "privacy policy",
        "free download",
        "limited time",
        "sponsored",
    ]
    hits = sum(1 for signal in signals if signal in lower)
    link_count = len(re.findall(r"https?://", text, flags=re.IGNORECASE))
    return hits >= 2 or link_count >= 8


@dataclass
class EmailSummary:
    id: str
    thread_id: str
    subject: str
    sender: str
    snippet: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EmailDetail:
    id: str
    thread_id: str
    subject: str
    sender: str
    recipients: list[str]
    body_text: str
    snippet: str
    message_id_header: str | None = None
    references: str | None = None
    body_html: str | None = None
    body_text_clean: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class BaseGmailClient(ABC):
    @abstractmethod
    def list_inbox_emails(self, limit: int = 20) -> list[EmailSummary]:
        raise NotImplementedError

    @abstractmethod
    def get_email(self, message_id: str) -> EmailDetail:
        raise NotImplementedError

    @abstractmethod
    def list_sent_messages(self, limit: int = 50) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def save_draft(
        self,
        thread_id: str,
        to: list[str],
        subject: str,
        body_text: str,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


class MockGmailClient(BaseGmailClient):
    """In-memory Gmail-like provider for local demos."""

    def __init__(self):
        self._emails = [
            EmailDetail(
                id="demo-1",
                thread_id="thread-demo-1",
                subject="Project update for Friday",
                sender="Alex Chen <alex@example.com>",
                recipients=["you@example.com"],
                body_text=(
                    "Hi,\n\nCould you send me a short update on the EmailAgent demo by this afternoon? "
                    "A few bullets are fine. If there are blockers, include them.\n\nThanks,\nAlex"
                ),
                snippet="Could you send me a short update on the EmailAgent demo by this afternoon?",
                message_id_header="<demo-1@example.com>",
                references="<root-demo@example.com>",
            ),
            EmailDetail(
                id="demo-2",
                thread_id="thread-demo-2",
                subject="Schedule a quick sync next week",
                sender="Priya Raman <priya@example.com>",
                recipients=["you@example.com"],
                body_text=(
                    "Hello,\n\nI wanted to see whether you are free for a 20 minute sync sometime next week "
                    "to talk through the Gmail assistant idea. Tuesday or Wednesday afternoon would work for me.\n\nBest,\nPriya"
                ),
                snippet="I wanted to see whether you are free for a 20 minute sync sometime next week.",
                message_id_header="<demo-2@example.com>",
                references=None,
            ),
        ]
        self._sent_samples = [
            {
                "id": "sent-1",
                "thread_id": "sent-thread-1",
                "subject": "Re: Meeting notes",
                "sender": "you@example.com",
                "body_text": "Hi Sam,\n\nThanks for sending this over. I reviewed the notes and added two action items below.\n\nBest,\nZhen",
                "snippet": "Thanks for sending this over.",
            },
            {
                "id": "sent-2",
                "thread_id": "sent-thread-2",
                "subject": "Re: Intro",
                "sender": "you@example.com",
                "body_text": "Hi,\n\nAppreciate the introduction. I am available Thursday after 2pm ET if that works.\n\nThanks,\nZhen",
                "snippet": "Appreciate the introduction.",
            },
        ]
        self._drafts: list[dict[str, Any]] = []

    def list_inbox_emails(self, limit: int = 20) -> list[EmailSummary]:
        return [
            EmailSummary(
                id=email.id,
                thread_id=email.thread_id,
                subject=email.subject,
                sender=email.sender,
                snippet=email.snippet,
            )
            for email in self._emails[:limit]
        ]

    def get_email(self, message_id: str) -> EmailDetail:
        for email in self._emails:
            if email.id == message_id:
                return email
        raise GmailClientError(f"Mock email not found: {message_id}")

    def list_sent_messages(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._sent_samples[:limit]

    def save_draft(
        self,
        thread_id: str,
        to: list[str],
        subject: str,
        body_text: str,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> dict[str, Any]:
        draft = {
            "id": f"draft-{len(self._drafts) + 1}",
            "thread_id": thread_id,
            "to": to,
            "subject": subject,
            "body_text": body_text,
            "in_reply_to": in_reply_to,
            "references": references,
        }
        self._drafts.append(draft)
        return draft


class GWSGmailClient(BaseGmailClient):
    """Gmail provider backed by the `gws` CLI."""

    def __init__(
        self,
        user_id: str = "me",
        gws_command: str = "gws",
        credentials_file: str | None = None,
    ):
        self.user_id = user_id
        self.gws_command = gws_command
        self.credentials_file = credentials_file
        self.cache_dir = Path(__file__).resolve().parents[1] / "cache"

    def list_inbox_emails(self, limit: int = 20) -> list[EmailSummary]:
        query = "in:inbox -in:drafts"
        try:
            data = self._run_gws(
                "gmail",
                "users",
                "messages",
                "list",
                params={"userId": self.user_id, "maxResults": limit, "q": query},
            )
            messages = data.get("messages", [])
            return [self._summary_from_message(msg["id"]) for msg in messages]
        except GmailClientError:
            return self._load_cached_emails(limit)

    def get_email(self, message_id: str) -> EmailDetail:
        try:
            data = self._get_message(message_id, format_="full")
            return self._detail_from_api_message(data)
        except GmailClientError:
            return self._load_cached_email_detail(message_id)

    def list_sent_messages(self, limit: int = 50) -> list[dict[str, Any]]:
        try:
            data = self._run_gws(
                "gmail",
                "users",
                "messages",
                "list",
                params={"userId": self.user_id, "maxResults": limit, "q": "in:sent"},
            )
            sent = []
            for item in data.get("messages", []):
                msg = self._get_message(item["id"], format_="full")
                detail = self._detail_from_api_message(msg)
                sent.append(
                    {
                        "id": detail.id,
                        "thread_id": detail.thread_id,
                        "subject": detail.subject,
                        "sender": detail.sender,
                        "body_text": (detail.body_text_clean or detail.body_text)[:4000],
                        "snippet": detail.snippet,
                    }
                )
            return sent
        except GmailClientError:
            path = self.cache_dir / "sent_history.json"
            if not path.exists():
                return []
            return json.loads(path.read_text())[:limit]

    def save_draft(
        self,
        thread_id: str,
        to: list[str],
        subject: str,
        body_text: str,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> dict[str, Any]:
        raw = self._build_raw_message(
            to=to,
            subject=subject,
            body_text=body_text,
            in_reply_to=in_reply_to,
            references=references,
        )
        payload: dict[str, Any] = {"message": {"raw": raw}}
        if thread_id:
            payload["message"]["threadId"] = thread_id
        return self._run_gws(
            "gmail",
            "users",
            "drafts",
            "create",
            params={"userId": self.user_id},
            body=payload,
        )

    def _summary_from_message(self, message_id: str) -> EmailSummary:
        msg = self._get_message(message_id, format_="metadata")
        detail = self._detail_from_api_message(msg)
        return EmailSummary(
            id=detail.id,
            thread_id=detail.thread_id,
            subject=detail.subject,
            sender=detail.sender,
            snippet=detail.snippet,
        )

    def _get_message(self, message_id: str, format_: str) -> dict[str, Any]:
        return self._run_gws(
            "gmail",
            "users",
            "messages",
            "get",
            params={"userId": self.user_id, "id": message_id, "format": format_},
        )

    def _run_gws(
        self,
        *parts: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        bridge = Path(__file__).resolve().parents[1] / "gws_bridge.py"
        command = [
            sys.executable,
            str(bridge),
            "--command",
            self.gws_command,
            *parts,
        ]
        if params is not None:
            command.extend(["--params", json.dumps(params, ensure_ascii=False)])
        if body is not None:
            command.extend(["--body", json.dumps(body, ensure_ascii=False)])

        env = None
        if self.credentials_file:
            env = os.environ.copy()
            env["GOOGLE_WORKSPACE_CLI_CREDENTIALS_FILE"] = self.credentials_file

        try:
            result = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
        except FileNotFoundError as exc:
            raise GmailClientError(
                "gws CLI not found. Install it with `npm install -g @googleworkspace/cli`, "
                "then run `gws auth setup` and `gws auth login`."
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip()
            stdout = (exc.stdout or "").strip()
            detail = stderr or stdout or str(exc)

            # On this cluster, the gws launcher sometimes succeeds only when invoked
            # through an interactive shell path that mirrors manual usage.
            if "glibc isn't compatible" in detail:
                retry = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    env=env,
                )
                if retry.returncode == 0:
                    output = retry.stdout.strip()
                    if not output:
                        return {}
                    output = self._extract_json_payload(output)
                    try:
                        return json.loads(output)
                    except json.JSONDecodeError as json_exc:
                        raise GmailClientError(
                            f"gws returned non-JSON output: {output[:500]}"
                        ) from json_exc
                retry_stderr = (retry.stderr or "").strip()
                retry_stdout = (retry.stdout or "").strip()
                detail = retry_stderr or retry_stdout or detail

            raise GmailClientError(f"gws command failed: {detail}") from exc

        output = result.stdout.strip()
        if not output:
            return {}
        output = self._extract_json_payload(output)
        try:
            return json.loads(output)
        except json.JSONDecodeError as exc:
            raise GmailClientError(f"gws returned non-JSON output: {output[:500]}") from exc

    def _extract_json_payload(self, output: str) -> str:
        """Strip banner lines some gws binaries print before the JSON body."""
        stripped = output.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            return stripped

        json_start = min(
            [idx for idx in (stripped.find("{"), stripped.find("[")) if idx != -1],
            default=-1,
        )
        if json_start == -1:
            return stripped
        return stripped[json_start:].strip()

    def _load_cached_emails(self, limit: int) -> list[EmailSummary]:
        path = self.cache_dir / "emails.json"
        if not path.exists():
            raise GmailClientError("gws failed and no cached inbox is available. Run sync_gmail_cache.py first.")
        data = json.loads(path.read_text())
        return [EmailSummary(**item) for item in data[:limit]]

    def _load_cached_email_detail(self, message_id: str) -> EmailDetail:
        path = self.cache_dir / "email_details.json"
        if not path.exists():
            raise GmailClientError("gws failed and no cached email details are available. Run sync_gmail_cache.py first.")
        data = json.loads(path.read_text())
        if message_id not in data:
            raise GmailClientError(f"Cached email not found: {message_id}")
        return EmailDetail(**data[message_id])

    def _detail_from_api_message(self, data: dict[str, Any]) -> EmailDetail:
        payload = data.get("payload", {})
        headers = self._header_map(payload.get("headers", []))
        body_html, body_text = self._extract_body_content(payload)
        body_text = body_text.strip() or data.get("snippet", "")

        recipients = []
        to_header = headers.get("to", "")
        if to_header:
            recipients = [part.strip() for part in to_header.split(",") if part.strip()]

        cleaned_body = clean_email_text(body_text)
        cleaned_snippet = clean_email_text(data.get("snippet", ""))
        if looks_like_css_blob(cleaned_body):
            cleaned_body = cleaned_snippet
        if is_marketing_like(body_text) and cleaned_body:
            cleaned_body = cleaned_body[:1200]

        return EmailDetail(
            id=data.get("id", ""),
            thread_id=data.get("threadId", ""),
            subject=headers.get("subject", "(No subject)"),
            sender=headers.get("from", ""),
            recipients=recipients,
            body_text=cleaned_body or cleaned_snippet,
            snippet=cleaned_snippet or data.get("snippet", ""),
            message_id_header=headers.get("message-id"),
            references=headers.get("references"),
            body_html=body_html,
            body_text_clean=cleaned_body or cleaned_snippet,
        )

    def _header_map(self, headers: list[dict[str, Any]]) -> dict[str, str]:
        return {
            str(item.get("name", "")).lower(): str(item.get("value", ""))
            for item in headers
        }

    def _extract_body_content(self, payload: dict[str, Any]) -> tuple[str | None, str]:
        mime_type = str(payload.get("mimeType", "")).lower()
        body = payload.get("body", {}) or {}

        if body.get("data"):
            decoded = self._decode_base64url(body["data"])
            if mime_type == "text/html":
                return decoded, self._html_to_text(decoded)
            return None, decoded

        plain_parts: list[str] = []
        html_parts: list[str] = []
        other_texts: list[str] = []
        for part in payload.get("parts", []) or []:
            part_html, part_text = self._extract_body_content(part)
            if part_html:
                html_parts.append(part_html)
            if not part_text:
                continue
            part_mime = str(part.get("mimeType", "")).lower()
            if part_mime == "text/plain":
                plain_parts.append(part_text)
            elif part_mime != "text/html":
                other_texts.append(part_text)

        body_html = "\n<hr>\n".join(html_parts).strip() or None
        if plain_parts:
            return body_html, "\n\n".join(plain_parts)
        if html_parts:
            return body_html, "\n\n".join(self._html_to_text(part) for part in html_parts if part)
        return body_html, "\n\n".join(other_texts)

    def _decode_base64url(self, data: str) -> str:
        missing_padding = (-len(data)) % 4
        padded = data + ("=" * missing_padding)
        raw = base64.urlsafe_b64decode(padded.encode("utf-8"))
        return raw.decode("utf-8", errors="replace")

    def _html_to_text(self, html: str) -> str:
        text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
        text = re.sub(r"</p\s*>", "\n\n", text, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = unescape(text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _build_raw_message(
        self,
        to: list[str],
        subject: str,
        body_text: str,
        in_reply_to: str | None,
        references: str | None,
    ) -> str:
        message = EmailMessage()
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
        if references:
            message["References"] = references
        message.set_content(body_text)
        raw_bytes = message.as_bytes()
        return base64.urlsafe_b64encode(raw_bytes).decode("utf-8").rstrip("=")


def build_gmail_client(
    *,
    provider: str = "mock",
    user_id: str,
    gws_command: str = "gws",
    credentials_file: str | None = None,
) -> BaseGmailClient:
    if provider == "mock":
        return MockGmailClient()
    if provider != "gws":
        raise GmailClientError(f"Unsupported gmail provider: {provider}")
    return GWSGmailClient(
        user_id=user_id,
        gws_command=gws_command,
        credentials_file=credentials_file,
    )
