"""Transactional alerts contain object names only, never data samples or request credentials."""

import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.config import get_settings
from ontopulse.core.database import get_session_factory
from ontopulse.models.orm import Alert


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


def send(channel: dict[str, str], message: str) -> None:
    kind = channel["kind"]
    if kind == "email":
        msg = EmailMessage()
        msg["From"] = channel["from"]
        msg["To"] = channel["to"]
        msg["Subject"] = "Onto Pulse 数据告警"
        msg.set_content(message)
        with smtplib.SMTP_SSL(
            channel["host"], int(channel.get("port", "465")), timeout=8
        ) as server:
            if channel.get("username"):
                server.login(channel["username"], channel["password"])
            server.send_message(msg)
        return
    body = {
        "slack": {"text": message},
        "feishu": {"msg_type": "text", "content": {"text": message}},
        "wecom": {"msgtype": "text", "text": {"content": message}},
        "dingtalk": {"msgtype": "text", "text": {"content": message}},
    }[kind]
    resp = httpx.post(channel["url"], json=body, timeout=8)
    resp.raise_for_status()
    if kind != "slack":
        data = resp.json()
        if data.get("errcode", data.get("code", data.get("StatusCode"))) != 0:
            raise ValueError("通知渠道未接受消息")


async def deliver() -> None:
    import asyncio

    channels = get_settings().alert_channels
    if not channels:
        return
    async with get_session_factory()() as db:
        entries = await db.scalars(
            select(Alert)
            .where(~Alert.delivered, Alert.attempts < 6, Alert.next_attempt <= datetime.now(UTC))
            .order_by(Alert.created_at)
            .limit(10)
            .with_for_update(skip_locked=True)
        )
        for e in entries:
            e.attempts += 1
            e.delivered = True
            for channel in channels:
                try:
                    await asyncio.to_thread(
                        send, channel, f"Onto Pulse · {e.topic} · {e.subject} · {e.namespace_id}"
                    )
                except Exception:
                    e.delivered = False
                    e.next_attempt = datetime.now(UTC) + timedelta(seconds=30 * 2**e.attempts)
        await db.commit()
