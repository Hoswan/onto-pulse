"""Credential encryption and deterministic content hashing utilities."""

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet

from ontopulse.core.config import get_settings


def _build_fernet() -> Fernet:
    settings = get_settings()
    if settings.encryption_key:
        key_bytes = settings.encryption_key.encode("utf-8")
    else:
        digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
        key_bytes = base64.urlsafe_b64encode(digest)
    return Fernet(key_bytes)


def encrypt_config(config: dict[str, Any]) -> str:
    """Encrypt a JSON-serializable connector configuration dictionary."""
    raw = json.dumps(config, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return _build_fernet().encrypt(raw).decode("utf-8")


def decrypt_config(token: str) -> dict[str, Any]:
    """Decrypt an encrypted connector configuration string back into a dict."""
    raw = _build_fernet().decrypt(token.encode("utf-8"))
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Decrypted connector configuration must be a JSON object")
    return data


def redact_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of connector config with sensitive keys masked."""
    sensitive_tokens = ("password", "secret", "token", "api_key", "key", "credential")
    redacted: dict[str, Any] = {}
    for k, v in config.items():
        if any(tok in k.lower() for tok in sensitive_tokens) and v or isinstance(v, str) and "://" in v and ("@" in v or "?" in v):
            redacted[k] = "******"
        elif isinstance(v, dict):
            redacted[k] = redact_config(v)
        else:
            redacted[k] = v
    return redacted


def sha256_text(text: str) -> str:
    """Compute hex SHA-256 digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(payload: Any) -> str:
    """Compute canonical SHA-256 digest of a JSON-serializable structure."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return sha256_text(canonical)
