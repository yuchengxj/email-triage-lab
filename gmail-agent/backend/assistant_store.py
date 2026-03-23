from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.gmail_client import EmailDetail


class AssistantStore:
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_path = self.cache_dir / 'assistant_artifacts.json'
        self.reply_memory_path = self.cache_dir / 'reply_memory.json'

    def get_artifact(self, email_id: str) -> dict[str, Any] | None:
        artifacts = self._load_json_object(self.artifacts_path)
        return artifacts.get(email_id)

    def save_artifact(
        self,
        email: EmailDetail,
        *,
        summary: dict[str, Any],
        draft: dict[str, Any],
        style_guide: dict[str, Any],
    ) -> dict[str, Any]:
        artifacts = self._load_json_object(self.artifacts_path)
        artifact = {
            'email_id': email.id,
            'thread_id': email.thread_id,
            'subject': email.subject,
            'sender': email.sender,
            'summary': summary,
            'draft': draft,
            'style_guide': style_guide,
            'updated_at': datetime.now(timezone.utc).isoformat(),
        }
        artifacts[email.id] = artifact
        self.artifacts_path.write_text(json.dumps(artifacts, ensure_ascii=False, indent=2))
        return artifact

    def update_draft(self, email_id: str, draft: dict[str, Any]) -> dict[str, Any] | None:
        artifacts = self._load_json_object(self.artifacts_path)
        artifact = artifacts.get(email_id)
        if not artifact:
            return None
        artifact['draft'] = draft
        artifact['updated_at'] = datetime.now(timezone.utc).isoformat()
        artifacts[email_id] = artifact
        self.artifacts_path.write_text(json.dumps(artifacts, ensure_ascii=False, indent=2))
        return artifact

    def record_reply_memory(self, email: EmailDetail, final_subject: str, final_body: str) -> dict[str, Any]:
        memories = self._load_json_list(self.reply_memory_path)
        entry = {
            'email_id': email.id,
            'thread_id': email.thread_id,
            'incoming_subject': email.subject,
            'incoming_sender': email.sender,
            'incoming_summary': (email.body_text_clean or email.body_text or email.snippet)[:1200],
            'final_subject': final_subject,
            'final_reply': final_body,
            'saved_at': datetime.now(timezone.utc).isoformat(),
        }
        memories.append(entry)
        self.reply_memory_path.write_text(json.dumps(memories, ensure_ascii=False, indent=2))
        return entry

    def list_reply_memories(self, limit: int = 50) -> list[dict[str, Any]]:
        memories = self._load_json_list(self.reply_memory_path)
        return memories[-limit:]

    def _load_json_object(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _load_json_list(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            return []
        return data if isinstance(data, list) else []
