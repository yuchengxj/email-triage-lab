from __future__ import annotations

from typing import Any

import httpx


class LLMClientError(RuntimeError):
    """Raised when the OpenAI-compatible backend fails."""


class LLMClient:
    """OpenAI-compatible client for vLLM, OpenAI, Anthropic proxy layers, etc."""

    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._client = httpx.AsyncClient(timeout=180.0)

    async def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        try:
            response = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            error_body = exc.response.text[:500] if exc.response else str(exc)
            status_code = exc.response.status_code if exc.response else "unknown"
            raise LLMClientError(f"LLM API error ({status_code}): {error_body}") from exc
        except Exception as exc:
            raise LLMClientError(f"LLM request failed: {exc}") from exc

    async def close(self) -> None:
        await self._client.aclose()
