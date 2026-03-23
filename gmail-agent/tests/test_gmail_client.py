from __future__ import annotations

import base64
import json
import subprocess
import unittest
from unittest.mock import patch

from backend.gmail_client import EmailDetail, GWSGmailClient, GmailClientError


def encode_text(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("utf-8").rstrip("=")


class GmailClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = GWSGmailClient(user_id="me", gws_command="gws")

    def test_extract_body_text_prefers_plain_text(self) -> None:
        payload = {
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/plain", "body": {"data": encode_text("Plain body")}},
                {"mimeType": "text/html", "body": {"data": encode_text("<p>HTML body</p>")}},
            ],
        }

        result = self.client._extract_body_text(payload)

        self.assertEqual(result, "Plain body")

    def test_detail_from_api_message_parses_headers_and_body(self) -> None:
        api_message = {
            "id": "msg-1",
            "threadId": "thread-1",
            "snippet": "Snippet text",
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Test Subject"},
                    {"name": "From", "value": "sender@example.com"},
                    {"name": "To", "value": "a@example.com, b@example.com"},
                    {"name": "Message-Id", "value": "<msg-1@example.com>"},
                    {"name": "References", "value": "<ref@example.com>"},
                ],
                "mimeType": "text/plain",
                "body": {"data": encode_text("Email body")},
            },
        }

        detail = self.client._detail_from_api_message(api_message)

        self.assertIsInstance(detail, EmailDetail)
        self.assertEqual(detail.subject, "Test Subject")
        self.assertEqual(detail.sender, "sender@example.com")
        self.assertEqual(detail.recipients, ["a@example.com", "b@example.com"])
        self.assertEqual(detail.body_text, "Email body")
        self.assertEqual(detail.message_id_header, "<msg-1@example.com>")
        self.assertEqual(detail.references, "<ref@example.com>")

    @patch("backend.gmail_client.subprocess.run")
    def test_run_gws_passes_params_and_body(self, run_mock) -> None:
        run_mock.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({"ok": True}),
            stderr="",
        )

        result = self.client._run_gws(
            "gmail",
            "users",
            "drafts",
            "create",
            params={"userId": "me"},
            body={"message": {"raw": "abc"}},
        )

        self.assertEqual(result, {"ok": True})
        called_command = run_mock.call_args.kwargs["args"] if "args" in run_mock.call_args.kwargs else run_mock.call_args.args[0]
        self.assertEqual(called_command[:4], ["gws", "gmail", "users", "drafts"])
        self.assertIn("--params", called_command)
        self.assertIn("--json", called_command)

    @patch("backend.gmail_client.subprocess.run", side_effect=FileNotFoundError)
    def test_run_gws_raises_clear_error_if_cli_missing(self, _: object) -> None:
        with self.assertRaises(GmailClientError) as ctx:
            self.client._run_gws("gmail", "users", "messages", "list")

        self.assertIn("gws CLI not found", str(ctx.exception))

    def test_extract_json_payload_ignores_gws_preamble(self) -> None:
        output = (
            "Your glibc isn't compatible; trying static musl binary instead\n"
            "{\"messages\":[{\"id\":\"1\",\"threadId\":\"1\"}]}"
        )

        parsed = self.client._extract_json_payload(output)

        self.assertEqual(parsed, "{\"messages\":[{\"id\":\"1\",\"threadId\":\"1\"}]}")
