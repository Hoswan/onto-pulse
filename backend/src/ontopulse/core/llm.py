"""Model-agnostic async OpenAI-compatible LLM client with deterministic fallback."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ontopulse.core.config import get_settings
from ontopulse.core.logging import get_logger

logger = get_logger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)


class LLMClient:
    """Lightweight OpenAI-compatible client supporting OpenAI, DeepSeek, Ollama, and vLLM."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def is_configured(self) -> bool:
        """True if an API key is provided or base_url targets a local model server."""
        if self.settings.llm_api_key.strip():
            return True
        url = self.settings.llm_base_url.lower()
        return any(host in url for host in ("localhost", "127.0.0.1", "ollama", "vllm"))

    async def chat_text(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1500,
    ) -> str | None:
        """Send a chat completion request. Returns None if unconfigured or unreachable."""
        if not self.is_configured:
            return None

        url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"

        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return str(data["choices"][0]["message"]["content"]).strip()
        except Exception as exc:
            logger.warning("llm_chat_fallback", error=str(exc))
            return None

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> dict[str, Any] | None:
        """Request structured JSON output from the configured LLM with safe extraction."""
        raw = await self.chat_text(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
        )
        if not raw:
            return None

        candidate = raw
        match = _JSON_BLOCK_RE.search(raw)
        if match:
            candidate = match.group(1)
        try:
            parsed = json.loads(candidate)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            logger.warning("llm_json_parse_failed", raw_preview=raw[:200])
            return None


def get_llm_client() -> LLMClient:
    return LLMClient()
