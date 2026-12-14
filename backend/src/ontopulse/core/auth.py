"""Authorize the control plane and the two delegated identities before routing."""

import re
import secrets
from datetime import UTC, datetime

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from ontopulse.core.config import get_settings
from ontopulse.core.database import get_session_factory
from ontopulse.core.security import sha256_text
from ontopulse.models.orm import AgentTask, GrantProfile, Namespace

READ = re.compile(r"GET (schema/discover|schema/show/[^/]+)")
CONSUME = re.compile(r"POST (retrieve/(search|traverse|ask|sql)|resolve|query/object|mcp|traces)")
TASK = re.compile(
    r"GET (sources|sources/[a-f0-9-]+/assets|changesets|evaluations/scenarios)|POST (changesets/propose|evaluations/runs)"
)
DAEMON = re.compile(
    r"GET runtimes|POST (runtimes/register|runtimes/[a-f0-9-]+/heartbeat|tasks/claim)"
)


def forbidden(message: str, status: int = 403) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


class OptionalAdminTokenMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path.rstrip("/")
        if not path.startswith("/api/"):
            return await call_next(request)
        expected = get_settings().admin_token.strip()
        auth = request.headers.get("authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        admin = request.headers.get("x-admin-token", "") or bearer
        grant = request.headers.get("x-grant-key") or (bearer if bearer.startswith("opk_") else "")
        task_key = bearer if bearer.startswith("opt_") else ""
        if (
            expected
            and admin
            and secrets.compare_digest(admin.encode(), expected.encode())
            and not grant
        ):
            return await call_next(request)
        if not grant and not task_key:
            if expected or get_settings().env == "production":
                return forbidden("请提供有效的管理员、工作空间或任务凭据", 401)
            return await call_next(request)
        if task_key and grant:
            return forbidden("不可混用任务和工作空间凭据")
        match = re.fullmatch(r"/api/v1/namespaces/([^/]+)/(.+)", path)
        global_mcp = path == "/api/v1/mcp"
        if not match and not global_mcp:
            return forbidden("仅允许访问已授权的工作空间")
        route = f"{request.method} {match.group(2) if match else 'mcp'}"
        async with get_session_factory()() as db:
            if task_key:
                pair = (
                    await db.execute(
                        select(AgentTask, Namespace.slug)
                        .join(Namespace, Namespace.id == AgentTask.namespace_id)
                        .where(
                            AgentTask.task_token_hash == sha256_text(task_key),
                            AgentTask.status.in_(["claimed", "running"]),
                            AgentTask.token_expires_at > datetime.now(UTC),
                        )
                    )
                ).first()
                if not pair:
                    return forbidden("任务已完成、过期或未授权", 401)
                task, slug = pair
                request.state.task_id = task.id
                allowed = (
                    READ.fullmatch(route)
                    or TASK.fullmatch(route)
                    or route
                    in (
                        "POST resolve",
                        "POST query/object",
                        "POST retrieve/ask",
                        f"POST tasks/{task.id}/logs",
                        f"POST tasks/{task.id}/complete",
                    )
                )
            else:
                identity = (
                    await db.execute(
                        select(GrantProfile, Namespace.slug)
                        .join(Namespace, Namespace.id == GrantProfile.namespace_id)
                        .where(
                            GrantProfile.api_key_hash == sha256_text(grant),
                            GrantProfile.is_active.is_(True),
                        )
                    )
                ).first()
                if not identity:
                    return forbidden("无效或停用的工作空间凭据")
                profile, slug = identity
                request.state.grant_slug = slug
                allowed = (
                    DAEMON.fullmatch(route)
                    if profile.role == "runtime"
                    else READ.fullmatch(route) or CONSUME.fullmatch(route)
                )
                if request.query_params.get("include_groundings") is not None:
                    return forbidden("映射详情仅限管理员")
            if not allowed or (match and match.group(1) != slug):
                return forbidden("该身份无权执行此操作")
        return await call_next(request)
