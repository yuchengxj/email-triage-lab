from __future__ import annotations

import unittest

from backend.drafter import EmailDrafter


class DummyLLMClient:
    async def chat(self, messages):  # pragma: no cover - not used in these tests
        raise NotImplementedError


class DrafterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.drafter = EmailDrafter(llm_client=DummyLLMClient())

    def test_parse_json_content_accepts_plain_json(self) -> None:
        result = self.drafter._parse_json_content('{"subject":"Hi","reply_text":"Hello","rationale":"ok"}')

        self.assertEqual(result["subject"], "Hi")

    def test_parse_json_content_accepts_fenced_json(self) -> None:
        content = """```json
{"subject":"Hi","reply_text":"Hello","rationale":"ok"}
```"""

        result = self.drafter._parse_json_content(content)

        self.assertEqual(result["reply_text"], "Hello")

    def test_parse_json_content_rejects_invalid_json(self) -> None:
        with self.assertRaises(ValueError):
            self.drafter._parse_json_content("not json")
