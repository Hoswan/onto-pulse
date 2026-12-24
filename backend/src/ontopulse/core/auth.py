"""Authorize the control plane and the two delegated identities before routing."""

import re
import secrets
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from ontopulse.core.config import get_settings
from ontopulse.core.database import get_session_factory
from ontopulse.core.security import sha256_text
from ontopulse.models.orm import AgentTask, AuditEntry, GrantProfile, Namespace, SessionTicket

actor: ContextVar[str] = ContextVar("actor", default="local")
profile_id: ContextVar[uuid.UUID | None] = ContextVar("profile_id", default=None)
objects: ContextVar[list[str] | None] = ContextVar("objects", default=None)


def record_object(name: str) -> None:
    names = objects.get()
    if names is not None and name not in names:
        names.append(name)


READ = re.compile(
    r"GET (live-graph/overview|ontologies(/.*)?|metrics|views|schema/(views|discover|show/[^/]+|operator/.+|action/[^/]+|wiki/.+)|operators|playbooks(/[^/]+)?|wikis|semantic-review)"
)
CONSUME = re.compile(
    r"POST (retrieve/(search|traverse|ask|sql)|resolve|query/(object|relation|operator|metric)|playbooks/search|mcp|traces)"
)
TASK = re.compile(
    r"GET (ontologies|sources|sources/[a-f0-9-]+/assets|changesets|evaluations/scenarios|operators|playbooks(/[^/]+)?|wikis|schema/wiki/.+|semantic-review|mining/drift)|POST (mining/baseline|sources/[a-f0-9-]+/(probe|probe-capabilities)|changesets/propose|evaluations/runs|evaluations/traces/grade|query/(relation|operator|metric)|playbooks/(search|distill))"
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
        if path in ("/api/v1/session/oidc", "/api/v1/session/callback", "/api/v1/session/options"):
            return await call_next(request)
        request.state.actor = "anonymous"
        request.state.role = "admin"

        async def execute(req: Request) -> Response:
            actor.set(req.state.actor)
            profile_id.set(getattr(req.state, "grant_id", None))
            return await call_next(req)

        from ontopulse.core.i18n import normalize_lang, request_lang

        lang_token = request_lang.set(
            normalize_lang(request.headers.get("accept-language"), default="zh")
        )
        a = actor.set("anonymous")
        g = profile_id.set(None)
        names: list[str] = []
        o = objects.set(names)
        status = 500
        try:
            response = await self.authorize(request, execute, path)
            status = response.status_code
            return response
        finally:
            request_lang.reset(lang_token)
            actor.reset(a)
            profile_id.reset(g)
            objects.reset(o)
            match = re.match(r"/api/v1/namespaces/([^/]+)", path)
            if (match or path in ("/api/v1/session", "/api/v1/mcp")) and not path.endswith(
                ("/heartbeat", "/claim")
            ):
                async with get_session_factory()() as db:
                    if hasattr(request.state, "task_id") and not path.endswith(
                        ("/logs", "/complete")
                    ):
                        task = await db.get(AgentTask, request.state.task_id, with_for_update=True)
                        if task and task.status in ("claimed", "running"):
                            stage = path.rsplit("/", 1)[-1]
                            desc = getattr(request.state, "task_stage_label", None) or {
                                "baseline": "提取结构基线 (L1)",
                                "assets": "读取来源结构",
                                "discover": "检查目录",
                                "ontologies": "检查领域本体",
                                "object": "核对业务对象",
                                "ask": "复算口径",
                                "propose": "提交候选方案",
                                "runs": "执行质量检查",
                                "sources": "检查来源",
                                "resolve": "匹配业务问题",
                            }.get(stage, "核对证据")
                            target_part = f" · {'、'.join(names[:5])}" if names else ""
                            outcome = " 已完成" if status < 400 else " 未完成"
                            task.log_tail = (
                                (task.log_tail or "") + "\n" + desc + target_part + outcome
                            )[-6000:]
                    if not hasattr(request.state, "action_log") and (
                        link := re.search(
                            r"/action-requests/([a-f0-9-]{36})/(approve|reconcile)$", path
                        )
                    ):
                        request.state.action_log = {
                            "request_id": link[1],
                            "stage": link[2],
                            "outcome": "blocked",
                        }
                    db.add(
                        AuditEntry(
                            workspace=match[1]
                            if match
                            else getattr(request.state, "grant_slug", "global"),
                            actor=request.state.actor,
                            operation=request.method + " " + path,
                            detail={"objects": names, **getattr(request.state, "action_log", {})},
                            status=status,
                        )
                    )
                    await db.commit()

    async def authorize(
        self, request: Request, call_next: RequestResponseEndpoint, path: str
    ) -> Response:
        expected = get_settings().admin_token.strip()
        auth = request.headers.get("authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        admin = request.headers.get("x-admin-token", "") or bearer
        grant = request.headers.get("x-grant-key") or (bearer if bearer.startswith("opk_") else "")
        task_key = bearer if bearer.startswith("opt_") else ""
        session_route = path == "/api/v1/session"
        gid = None
        cookie = request.cookies.get("op_session")
        if cookie and not admin and not grant:
            if request.method != "GET" and request.headers.get("x-onto-client") != "studio":
                return forbidden("缺少工作台请求标记")
            async with get_session_factory()() as session:
                ticket = await session.get(SessionTicket, sha256_text(cookie))
                if not ticket or ticket.expires_at <= datetime.now(UTC):
                    return forbidden("登录已过期", 401)
                request.state.actor = ticket.subject
                gid = ticket.grant_id
                if not gid:
                    if ticket.subject != "admin" or not expected:
                        return forbidden("请重新登录", 401)
                    await session.close()
                    return await call_next(request)
        if (
            expected
            and admin
            and secrets.compare_digest(admin.encode(), expected.encode())
            and not grant
        ):
            request.state.actor = "admin"
            return await call_next(request)
        if not grant and not task_key and not gid:
            if expected or get_settings().env == "production":
                return forbidden("请提供有效的管理员、工作空间或任务凭据", 401)
            request.state.actor = "local"
            return await call_next(request)
        if task_key and grant:
            return forbidden("不可混用任务和工作空间凭据")
        match = re.fullmatch(r"/api/v1/namespaces/([^/]+)/(.+)", path)
        global_mcp = path == "/api/v1/mcp"
        listing = path == "/api/v1/namespaces" and request.method == "GET"
        if not match and not global_mcp and not ((listing or session_route) and not task_key):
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
                request.state.actor = "task:" + str(task.id)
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
                            GrantProfile.id == gid
                            if gid
                            else GrantProfile.api_key_hash == sha256_text(grant),
                            GrantProfile.is_active.is_(True),
                        )
                    )
                ).first()
                if not identity:
                    return forbidden("无效或停用的工作空间凭据", 401 if gid else 403)
                profile, slug = identity
                request.state.grant_slug = slug
                request.state.role = profile.role
                request.state.grant_id = profile.id
                if not gid:
                    request.state.actor = "grant:" + str(profile.id)
                if profile.role != "runtime" and (listing or session_route):
                    await db.close()
                    return await call_next(request)
                if gid and route == "POST mcp":
                    return forbidden("MCP 需显式提供身份凭据")
                allowed = (
                    DAEMON.fullmatch(route)
                    if profile.role == "runtime"
                    else READ.fullmatch(route)
                    or CONSUME.fullmatch(route)
                    or re.fullmatch(r"GET action-requests/[a-f0-9-]+", route)
                )
                if profile.role == "consumer" and route in (
                    "GET action-requests",
                    "POST exec/action",
                ):
                    # Restricted to the caller's inbox and explicitly delegated decision policies.
                    allowed = True
                if profile.role in ("steward", "data_engineer"):
                    allowed = allowed or re.fullmatch(
                        r"GET (sources|changesets(/[^/]+)?|evaluations/.*|ontologies(/.*)?|metrics|actions(/candidates)?|experiences|runtimes|tasks(/events)?|mining/drift|action-requests|alerts)|POST (changesets/[^/]+/preview|evaluations/runs|exec/action)",
                        route,
                    )
                if profile.role == "data_engineer":
                    allowed = allowed or re.fullmatch(
                        r"(GET|POST|PUT|PATCH|DELETE) (sources(/.*)?|mining(/.*)?|runtimes(/.*)?|jobs(/.*)?|tasks(/.*)?|metrics|actions(/.*)?|experiences|ontologies/import/w3c|changesets/propose)",
                        route,
                    )
                if profile.role == "steward":
                    allowed = allowed or re.fullmatch(
                        r"GET (audit|action-history(/[a-f0-9-]+)?)|(POST|PATCH|DELETE) (changesets/propose|changesets/[^/]+/.*|ontologies/[^/]+/versions/.*|evaluations/.*|action-requests/.*)",
                        route,
                    )
                if request.query_params.get("include_groundings") is not None:
                    return forbidden("映射详情仅限管理员")
            if not allowed or (match and match.group(1) != slug):
                return forbidden("该身份无权执行此操作")
        return await call_next(request)
