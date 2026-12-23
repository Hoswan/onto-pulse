"""Encrypted persistent platform settings backed by PostgreSQL `system_settings`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.logging import get_logger
from ontopulse.core.security import decrypt_config, encrypt_config
from ontopulse.models.orm import SystemSetting

logger = get_logger(__name__)

KEY_LLM_CONFIG = "llm_config"
KEY_ALERT_CHANNELS = "alert_channels"
KEY_OIDC_GROUP_MAPPINGS = "oidc_group_mappings"


async def load_setting(session: AsyncSession, key: str) -> dict[str, Any] | None:
    """Decrypt and return a persisted setting dictionary, or None if unset."""
    row = await session.get(SystemSetting, key)
    if row is None or not row.encrypted_value:
        return None
    try:
        data = decrypt_config(row.encrypted_value)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning("system_setting_decrypt_failed", key=key, error=str(exc))
        return None


async def save_setting(
    session: AsyncSession,
    key: str,
    value: dict[str, Any],
    *,
    updated_by: str = "system",
) -> dict[str, Any]:
    """Encrypt and upsert a platform setting dictionary into PostgreSQL."""
    token = encrypt_config(value)
    row = await session.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(
            key=key,
            encrypted_value=token,
            updated_by=updated_by[:128],
            updated_at=datetime.now(UTC),
        )
        session.add(row)
    else:
        row.encrypted_value = token
        row.updated_by = updated_by[:128]
        row.updated_at = datetime.now(UTC)
    await session.flush()
    return value
