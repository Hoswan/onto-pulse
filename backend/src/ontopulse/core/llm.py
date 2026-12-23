"""Model-agnostic async OpenAI-compatible LLM & Embedding client with Function Calling and PII redaction."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ontopulse.core.config import get_settings
from ontopulse.core.logging import get_logger

logger = get_logger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86)?1[3-9]\d{9}(?!\d)|(?<!\d)\d{3}-\d{3}-\d{4}(?!\d)")

# Runtime cached overrides backed by PostgreSQL `system_settings` (key="llm_config")
_RUNTIME_LLM_OVERRIDES: dict[str, Any] = {}


def set_runtime_llm_config(
    *,
    llm_base_url: str | None = None,
    llm_api_key: str | None = None,
    llm_model: str | None = None,
    embedding_model: str | None = None,
) -> dict[str, Any]:
    """Update in-process LLM configuration cache safely."""
    if llm_base_url is not None:
        _RUNTIME_LLM_OVERRIDES["llm_base_url"] = llm_base_url.strip()
    if llm_api_key is not None:
        _RUNTIME_LLM_OVERRIDES["llm_api_key"] = llm_api_key.strip()
    if llm_model is not None:
        _RUNTIME_LLM_OVERRIDES["llm_model"] = llm_model.strip()
    if embedding_model is not None:
        _RUNTIME_LLM_OVERRIDES["embedding_model"] = embedding_model.strip()
    return get_effective_llm_config(redact_key=True)


async def refresh_llm_config_from_db(session: Any) -> dict[str, Any]:
    """Load persisted encrypted LLM config from PostgreSQL into the runtime cache."""
    from ontopulse.core.settings_store import KEY_LLM_CONFIG, load_setting

    stored = await load_setting(session, KEY_LLM_CONFIG)
    if isinstance(stored, dict):
        for k in ("llm_base_url", "llm_api_key", "llm_model", "embedding_model"):
            if k in stored and stored[k] is not None:
                _RUNTIME_LLM_OVERRIDES[k] = str(stored[k]).strip()
    return get_effective_llm_config(redact_key=True)


async def persist_llm_config(
    session: Any,
    *,
    llm_base_url: str | None = None,
    llm_api_key: str | None = None,
    llm_model: str | None = None,
    embedding_model: str | None = None,
    updated_by: str = "admin",
) -> dict[str, Any]:
    """Persist encrypted LLM settings to PostgreSQL and sync the in-process cache."""
    from ontopulse.core.settings_store import KEY_LLM_CONFIG, load_setting, save_setting

    existing = await load_setting(session, KEY_LLM_CONFIG) or {}
    merged = dict(existing)
    if llm_base_url is not None:
        merged["llm_base_url"] = llm_base_url.strip()
    if llm_api_key is not None and llm_api_key.strip() and not set(llm_api_key.strip()) <= {"*"}:
        merged["llm_api_key"] = llm_api_key.strip()
    if llm_model is not None:
        merged["llm_model"] = llm_model.strip()
    if embedding_model is not None:
        merged["embedding_model"] = embedding_model.strip()

    await save_setting(session, KEY_LLM_CONFIG, merged, updated_by=updated_by)
    set_runtime_llm_config(
        llm_base_url=merged.get("llm_base_url"),
        llm_api_key=merged.get("llm_api_key"),
        llm_model=merged.get("llm_model"),
        embedding_model=merged.get("embedding_model"),
    )
    return get_effective_llm_config(redact_key=True)


def get_effective_llm_config(redact_key: bool = True) -> dict[str, Any]:
    """Return effective LLM settings combining env defaults and persisted overrides."""
    s = get_settings()
    base_url = str(_RUNTIME_LLM_OVERRIDES.get("llm_base_url") or s.llm_base_url)
    api_key = str(_RUNTIME_LLM_OVERRIDES.get("llm_api_key") if "llm_api_key" in _RUNTIME_LLM_OVERRIDES else s.llm_api_key)
    model = str(_RUNTIME_LLM_OVERRIDES.get("llm_model") or s.llm_model)
    emb_model = str(_RUNTIME_LLM_OVERRIDES.get("embedding_model") or s.embedding_model)
    configured = bool(api_key.strip()) or any(
        h in base_url.lower() for h in ("localhost", "127.0.0.1", "ollama", "vllm", "host.docker.internal")
    )
    return {
        "llm_base_url": base_url,
        "llm_api_key": ("******" if api_key else "") if redact_key else api_key,
        "has_api_key": bool(api_key),
        "llm_model": model,
        "embedding_model": emb_model,
        "embedding_dim": s.embedding_dim,
        "redact_pii_for_llm": s.redact_pii_for_llm,
        "is_configured": configured,
        "persisted": True,
    }


def redact_pii_text(text: str) -> str:
    """Mask common PII patterns (emails, phone numbers) before sending context to external LLMs."""
    if not get_settings().redact_pii_for_llm:
        return text
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


class LLMClient:
    """OpenAI-compatible async client supporting Chat, JSON, Function Calling, and Embeddings."""

    def __init__(self) -> None:
        self._cfg = get_effective_llm_config(redact_key=False)

    @property
    def is_configured(self) -> bool:
        return bool(self._cfg["is_configured"])

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._cfg["llm_api_key"]:
            headers["Authorization"] = f"Bearer {self._cfg['llm_api_key']}"
        return headers

    async def test_connection(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "未配置 LLM API Key 或本地 Ollama/vLLM 地址（当前运行在离线确定性模式）"
        reply = await self.chat_text(
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
            temperature=0.0,
            max_tokens=16,
        )
        if reply:
            return True, f"模型连通正常 ({self._cfg['llm_model']}): {reply[:60]}"
        return False, f"无法连接至 {self._cfg['llm_base_url']} (model={self._cfg['llm_model']})"

    async def chat_text(
        self,
        messages: list[dict[str, Any]],
        temperature: float = 0.2,
        max_tokens: int = 1600,
    ) -> str | None:
        if not self.is_configured:
            return None

        url = f"{str(self._cfg['llm_base_url']).rstrip('/')}/chat/completions"
        safe_msgs = [
            {**m, "content": redact_pii_text(m["content"])} if isinstance(m.get("content"), str) else m
            for m in messages
        ]
        payload = {
            "model": self._cfg["llm_model"],
            "messages": safe_msgs,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                return str(data["choices"][0]["message"]["content"]).strip()
        except Exception as exc:
            logger.warning("llm_chat_fallback", error=str(exc))
            return None

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float = 0.1,
        max_tokens: int = 1600,
    ) -> dict[str, Any] | None:
        """Send an OpenAI-compatible tool-calling completion request. Returns raw assistant message dict."""
        if not self.is_configured:
            return None

        url = f"{str(self._cfg['llm_base_url']).rstrip('/')}/chat/completions"
        safe_msgs = [
            {**m, "content": redact_pii_text(m["content"])} if isinstance(m.get("content"), str) else m
            for m in messages
        ]
        payload = {
            "model": self._cfg["llm_model"],
            "messages": safe_msgs,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                msg = data["choices"][0]["message"]
                return msg if isinstance(msg, dict) else None
        except Exception as exc:
            logger.warning("llm_tool_call_fallback", error=str(exc))
            return None

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> dict[str, Any] | None:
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

    async def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
        """Generate dense vector embeddings aligned to configured `embedding_dim` for pgvector."""
        if not self.is_configured or not texts:
            return None

        url = f"{str(self._cfg['llm_base_url']).rstrip('/')}/embeddings"
        target_dim = int(self._cfg["embedding_dim"])
        payload = {
            "model": self._cfg["embedding_model"],
            "input": [redact_pii_text(t[:6000]) for t in texts],
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                vectors: list[list[float]] = []
                for it in items:
                    vec = [float(v) for v in it["embedding"]]
                    if len(vec) > target_dim:
                        vec = vec[:target_dim]
                    elif len(vec) < target_dim:
                        vec = vec + [0.0] * (target_dim - len(vec))
                    vectors.append(vec)
                return vectors if len(vectors) == len(texts) else None
        except Exception as exc:
            logger.warning("llm_embed_fallback", error=str(exc))
            return None


def get_llm_client() -> LLMClient:
    return LLMClient()
