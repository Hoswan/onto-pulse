"""System settings: persisted LLM config, signed Alert Channels (DingTalk/Feishu/Slack/Webhook), and OIDC Group Mappings."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import actor as current_actor
from ontopulse.core.database import get_db_session
from ontopulse.core.llm import (
    get_llm_client,
    persist_llm_config,
    refresh_llm_config_from_db,
)
from ontopulse.core.settings_store import (
    KEY_ALERT_CHANNELS,
    KEY_OIDC_GROUP_MAPPINGS,
    load_setting,
    save_setting,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])


class LlmConfigUpdate(BaseModel):
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    embedding_model: str | None = None


@router.get("/llm")
async def get_llm_settings(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await refresh_llm_config_from_db(session)


@router.put("/llm")
async def update_llm_settings(
    body: LlmConfigUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await persist_llm_config(
        session,
        llm_base_url=body.llm_base_url,
        llm_api_key=body.llm_api_key,
        llm_model=body.llm_model,
        embedding_model=body.embedding_model,
        updated_by=current_actor.get() or "admin",
    )


@router.post("/llm/test")
async def test_llm_settings(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    await refresh_llm_config_from_db(session)
    ok, message = await get_llm_client().test_connection()
    return {"ok": ok, "message": message}


# ---------------------------------------------------------------------------
# Alert Channels (DingTalk / Feishu HMAC-SHA256 / Slack / Generic Webhook)
# ---------------------------------------------------------------------------


class AlertChannelItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=128)
    kind: Literal["dingtalk", "feishu", "slack", "webhook"] = "webhook"
    webhook_url: str = Field(..., min_length=1, max_length=1024)
    secret: str = ""
    enabled: bool = True
    topics: list[str] = Field(default_factory=list)


class AlertChannelsUpdate(BaseModel):
    channels: list[AlertChannelItem] = Field(default_factory=list)


class AlertChannelTestRequest(BaseModel):
    kind: Literal["dingtalk", "feishu", "slack", "webhook"] = "webhook"
    webhook_url: str = Field(..., min_length=1, max_length=1024)
    secret: str = ""
    name: str = "onto-pulse"


def build_signed_alert_request(
    *,
    kind: str,
    webhook_url: str,
    secret: str,
    title: str,
    text: str,
) -> tuple[str, dict[str, Any]]:
    """Build vendor-formatted JSON payload & optional HMAC-SHA256 signature for DingTalk/Feishu/Slack/Webhook."""
    url = webhook_url.strip()
    if kind == "dingtalk":
        if secret.strip():
            ts = str(int(time.time() * 1000))
            string_to_sign = f"{ts}\n{secret.strip()}".encode()
            hmac_code = hmac.new(secret.strip().encode("utf-8"), string_to_sign, digestmod=hashlib.sha256).digest()
            sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}timestamp={ts}&sign={sign}"
        return url, {"msgtype": "markdown", "markdown": {"title": title, "text": f"### {title}\n\n{text}"}}

    if kind == "feishu":
        payload: dict[str, Any] = {
            "msg_type": "text",
            "content": {"text": f"[{title}]\n{text}"},
        }
        if secret.strip():
            ts = str(int(time.time()))
            string_to_sign = f"{ts}\n{secret.strip()}".encode()
            hmac_code = hmac.new(string_to_sign, b"", digestmod=hashlib.sha256).digest()
            payload["timestamp"] = ts
            payload["sign"] = base64.b64encode(hmac_code).decode("utf-8")
        return url, payload

    if kind == "slack":
        return url, {"text": f"*{title}*\n{text}"}

    return url, {"source": "onto-pulse", "title": title, "text": text}


@router.get("/alert-channels")
async def get_alert_channels(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    stored = await load_setting(session, KEY_ALERT_CHANNELS) or {"channels": []}
    redacted = []
    for ch in stored.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        redacted.append(
            {
                **ch,
                "secret": "******" if ch.get("secret") else "",
                "has_secret": bool(ch.get("secret")),
            }
        )
    return {"channels": redacted}


@router.put("/alert-channels")
async def save_alert_channels(
    body: AlertChannelsUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    existing = await load_setting(session, KEY_ALERT_CHANNELS) or {"channels": []}
    prev_secrets = {
        str(c.get("id")): str(c.get("secret") or "")
        for c in (existing.get("channels") or [])
        if isinstance(c, dict)
    }
    saved_list: list[dict[str, Any]] = []
    for item in body.channels:
        raw_secret = item.secret.strip()
        if not raw_secret or set(raw_secret) <= {"*"}:
            raw_secret = prev_secrets.get(item.id, "")
        saved_list.append(
            {
                "id": item.id,
                "name": item.name.strip(),
                "kind": item.kind,
                "webhook_url": item.webhook_url.strip(),
                "secret": raw_secret,
                "enabled": item.enabled,
                "topics": item.topics,
            }
        )
    await save_setting(
        session,
        KEY_ALERT_CHANNELS,
        {"channels": saved_list},
        updated_by=current_actor.get() or "admin",
    )
    return await get_alert_channels(session)


@router.post("/alert-channels/test")
async def test_alert_channel(body: AlertChannelTestRequest) -> dict[str, Any]:
    if not body.webhook_url.startswith(("http://", "https://")):
        raise HTTPException(422, "Webhook URL 必须以 http:// 或 https:// 开头")
    url, payload = build_signed_alert_request(
        kind=body.kind,
        webhook_url=body.webhook_url,
        secret=body.secret,
        title=f"onto-pulse 通道连通测试 · {body.name}",
        text="这是一条来自 onto-pulse 告警通道配置的测试消息，说明 Webhook 与签名配置正常。",
    )
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, json=payload)
        ok = 200 <= resp.status_code < 300
        return {
            "ok": ok,
            "status_code": resp.status_code,
            "message": f"HTTP {resp.status_code}" + ("" if ok else f": {resp.text[:160]}"),
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": str(exc)}


# ---------------------------------------------------------------------------
# Dynamic OIDC Group -> Workspace/Role Mappings (DB-backed)
# ---------------------------------------------------------------------------


class OidcGroupMappingRule(BaseModel):
    group: str = Field(..., min_length=1, max_length=128)
    workspace_slug: str = Field(..., min_length=1, max_length=128)
    role: Literal["consumer", "steward", "data_engineer", "admin"] = "consumer"


class OidcGroupMappingsUpdate(BaseModel):
    mappings: list[OidcGroupMappingRule] = Field(default_factory=list)


@router.get("/oidc-mappings")
async def get_oidc_group_mappings(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    stored = await load_setting(session, KEY_OIDC_GROUP_MAPPINGS) or {"mappings": []}
    return {"mappings": stored.get("mappings") or []}


@router.put("/oidc-mappings")
async def save_oidc_group_mappings(
    body: OidcGroupMappingsUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = {"mappings": [m.model_dump() for m in body.mappings]}
    await save_setting(
        session,
        KEY_OIDC_GROUP_MAPPINGS,
        data,
        updated_by=current_actor.get() or "admin",
    )
    return data
