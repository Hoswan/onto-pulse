"""Lightweight bilingual (zh / en) request & workspace language helpers."""

from __future__ import annotations

from contextvars import ContextVar

request_lang: ContextVar[str] = ContextVar("request_lang", default="zh")


def normalize_lang(raw: str | None, default: str = "zh") -> str:
    """Normalize an Accept-Language header or workspace language code to 'en' or 'zh'."""
    if not raw:
        return default
    first = raw.split(",", 1)[0].split(";", 1)[0].strip().lower()
    if first.startswith("en"):
        return "en"
    if first.startswith("zh"):
        return "zh"
    return default


def current_lang(override: str | None = None) -> str:
    """Return 'en' or 'zh' based on explicit override or current HTTP request Accept-Language."""
    if override:
        return normalize_lang(override, default=request_lang.get())
    return request_lang.get()


def tr(zh: str, en: str, *, lang: str | None = None) -> str:
    """Return bilingual text based on effective language ('zh' or 'en')."""
    return en if current_lang(lang) == "en" else zh
