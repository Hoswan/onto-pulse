"""Transactional alerts with DB-configured DingTalk/Feishu HMAC-SHA256, Slack, and Webhook fan-out."""

import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.system import build_signed_alert_request
from ontopulse.core.config import get_settings
from ontopulse.core.database import get_session_factory
from ontopulse.core.settings_store import KEY_ALERT_CHANNELS, load_setting
from ontopulse.models.orm import Alert, Namespace


async def enqueue(db: AsyncSession, ns: uuid.UUID, topic: str, subject: str) -> None:
    if await db.scalar(
        select(Alert.id).where(
            Alert.namespace_id == ns,
            Alert.topic == topic,
            Alert.subject == subject,
            Alert.created_at >= datetime.now(UTC) - timedelta(minutes=10),
        )
    ):
        return
    db.add(Alert(namespace_id=ns, topic=topic, subject=subject))


def send(channel: dict[str, str], message: str, *, title: str = "Onto Pulse 数据告警") -> None:
    kind = channel["kind"]
    if kind == "email":
        msg = EmailMessage()
        msg["From"] = channel["from"]
        msg["To"] = channel["to"]
        msg["Subject"] = title
        msg.set_content(message)
        with smtplib.SMTP_SSL(
            channel["host"], int(channel.get("port", "465")), timeout=8
        ) as server:
            if channel.get("username"):
                server.login(channel["username"], channel["password"])
            server.send_message(msg)
        return
    if kind == "wecom":
        resp = httpx.post(channel["url"], json={"msgtype": "text", "text": {"content": message}}, timeout=8)
        resp.raise_for_status()
        data = resp.json()
        if data.get("errcode", 0) != 0:
            raise ValueError("企业微信通道未接受消息")
        return

    webhook_url = channel.get("webhook_url") or channel.get("url") or ""
    secret = channel.get("secret", "")
    url, body = build_signed_alert_request(
        kind=kind,
        webhook_url=webhook_url,
        secret=secret,
        title=title,
        text=message,
    )
    resp = httpx.post(url, json=body, timeout=8)
    resp.raise_for_status()
    if kind in ("dingtalk", "feishu"):
        data = resp.json()
        if data.get("errcode", data.get("code", data.get("StatusCode", 0))) != 0:
            raise ValueError("通知渠道未接受消息")


async def deliver() -> None:
    import asyncio

    env_channels = list(get_settings().alert_channels or [])
    async with get_session_factory()() as db:
        db_cfg = await load_setting(db, KEY_ALERT_CHANNELS) or {"channels": []}
        db_channels = [
            c
            for c in (db_cfg.get("channels") or [])
            if isinstance(c, dict) and c.get("enabled", True) and c.get("webhook_url")
        ]
        channels = [*env_channels, *db_channels]
        if not channels:
            return
        entries = list(
            (
                await db.scalars(
                    select(Alert)
                    .where(~Alert.delivered, Alert.attempts < 6, Alert.next_attempt <= datetime.now(UTC))
                    .order_by(Alert.created_at)
                    .limit(10)
                    .with_for_update(skip_locked=True)
                )
            ).all()
        )
        ns_map: dict[uuid.UUID, str] = {}
        if entries:
            ns_ids = list({e.namespace_id for e in entries})
            for ns in (await db.scalars(select(Namespace).where(Namespace.id.in_(ns_ids)))).all():
                ns_map[ns.id] = f"{ns.name} ({ns.slug})"

        for e in entries:
            e.attempts += 1
            e.delivered = True
            ws_label = ns_map.get(e.namespace_id, str(e.namespace_id))
            title = f"Onto Pulse 告警 · {e.topic}"
            body_text = f"工作空间：{ws_label}\n告警对象：{e.subject}\n事件类型：{e.topic}"
            for channel in channels:
                topics = channel.get("topics") or []
                if topics and e.topic not in topics:
                    continue
                try:
                    await asyncio.to_thread(send, channel, body_text, title=title)
                except Exception:
                    e.delivered = False
                    e.next_attempt = datetime.now(UTC) + timedelta(minutes=2 ** min(e.attempts, 5))
        await db.commit()
