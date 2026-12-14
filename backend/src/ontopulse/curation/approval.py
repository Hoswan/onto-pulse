"""An approval authorizes one execution of the exact preview by its author."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jsonschema
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import actor, record_object
from ontopulse.core.security import encrypt_config, sha256_json
from ontopulse.models.orm import ActionRequest, DataSource, OntologyAction


async def authorize_action(
    db: AsyncSession,
    action: OntologyAction,
    params: dict[str, Any],
    request_id: str | None,
    dry: bool,
) -> str:
    record_object(action.name)
    schema = action.input_schema_json or {}
    if any(key in str(schema) for key in ("$ref", "$dynamicRef")):
        raise ValueError("参数结构须内联")
    try:
        jsonschema.Draft202012Validator(schema).validate(params)
    except jsonschema.ValidationError as exc:
        raise ValueError("请核对动作参数类型和取值") from exc
    src = await db.get(DataSource, action.data_source_id) if action.data_source_id else None
    if src and src.namespace_id != action.namespace_id:
        raise ValueError("来源不可用")
    now = datetime.now(UTC)
    uid = uuid.uuid4() if dry else uuid.UUID(request_id or "")
    digest = sha256_json(
        [
            str(uid),
            str(action.id),
            action.binding_kind,
            action.binding_spec_json,
            schema,
            params,
            str(action.data_source_id),
            src.encrypted_config if src else None,
        ]
    )
    if dry:
        db.add(
            ActionRequest(
                id=uid,
                namespace_id=action.namespace_id,
                action_name=action.name,
                digest=digest,
                payload=encrypt_config(params),
                actor=actor.get(),
                expires_at=now + timedelta(minutes=30),
            )
        )
        await db.flush()
    else:
        row = await db.scalar(
            select(ActionRequest)
            .where(ActionRequest.namespace_id == action.namespace_id, ActionRequest.id == uid)
            .with_for_update()
        )
        if (
            not row
            or row.actor != actor.get()
            or row.digest != digest
            or row.expires_at <= now
            or row.state != "approved"
            or not row.reviewer
            or row.reviewer == row.actor
        ):
            raise ValueError("请重新预演并由另一位负责人批准")
        row.state = "consumed"
        await db.commit()
    return str(uid)


async def review(db: AsyncSession, ns: uuid.UUID, uid: uuid.UUID, approve: bool) -> dict[str, str]:
    row = await db.scalar(
        select(ActionRequest)
        .where(ActionRequest.namespace_id == ns, ActionRequest.id == uid)
        .with_for_update()
    )
    if not row or row.state != "pending" or row.expires_at <= datetime.now(UTC):
        raise HTTPException(409, "审批已失效")
    if row.actor == actor.get():
        raise HTTPException(403, "需要另一位负责人审批")
    row.reviewer = actor.get()
    row.state = "approved" if approve else "rejected"
    return {"state": row.state}
