"""Retrieval (Search, Traverse, 3-Tier Ask, Federated SQL) and HTTP JSON-RPC MCP endpoints."""

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.mcp_server.server import (
    MCP_TOOL_SPECS,
    PROGRESSIVE_MCP_TOOL_SPECS,
    dispatch_mcp_tool,
)
from ontopulse.models.orm import GrantProfile
from ontopulse.retrieval.engine import agentic_retrieve, search_ontology, traverse_ontology
from ontopulse.retrieval.federated_sql import execute_federated_sql
from ontopulse.retrieval.resolver import (
    discover_catalog,
    execute_ontology_action,
    query_ontology_object,
    resolve_intent,
    show_schema_entity,
    traverse_relation_instances,
)

router = APIRouter(tags=["retrieval-and-mcp"])


async def _resolve_optional_grant(
    session: AsyncSession, namespace_id: Any, grant_key: str | None
) -> GrantProfile | None:
    from ontopulse.core.auth import profile_id

    if not grant_key:
        if gid := profile_id.get():
            profile = await session.get(GrantProfile, gid)
            if not profile or profile.namespace_id != namespace_id or not profile.is_active:
                raise HTTPException(403, "工作空间授权已失效")
            return profile
        return None
    key_hash = sha256_text(grant_key)
    grant = await session.scalar(
        select(GrantProfile).where(
            GrantProfile.namespace_id == namespace_id,
            GrantProfile.api_key_hash == key_hash,
            GrantProfile.is_active.is_(True),
        )
    )
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or inactive X-Grant-Key for this namespace",
        )
    return grant


def _extract_grant_header(x_grant_key: str | None, authorization: str | None) -> str | None:
    if x_grant_key:
        return x_grant_key
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization[7:].strip()
        if tok.startswith("opk_"):
            return tok
    return None


class SearchRequest(BaseModel):
    query: str = ""
    domain_tag: str | None = None
    view: str | None = None
    limit: int = Field(default=10, ge=1, le=50)


@router.get("/api/v1/namespaces/{slug}/schema/views")
async def api_schema_views(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """L0 progressive discovery: list curated semantic Views for scalable workspace navigation."""
    from ontopulse.models.orm import OntologyView

    ns = await get_namespace_or_404(session, slug)
    rows = list(
        (
            await session.scalars(
                select(OntologyView)
                .where(OntologyView.namespace_id == ns.id)
                .order_by(OntologyView.slug.asc())
            )
        ).all()
    )
    return {
        "views": [
            {
                "id": str(v.id),
                "slug": v.slug,
                "name": v.name,
                "description": v.description,
                "class_names": v.class_names or [],
                "relation_names": v.relation_names or [],
                "metric_names": v.metric_names or [],
                "action_names": v.action_names or [],
            }
            for v in rows
        ]
    }


@router.get("/api/v1/namespaces/{slug}/schema/discover")
async def api_schema_discover(
    slug: str,
    domain: str | None = None,
    view: str | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """L0 progressive discovery: compact catalog of published business objects, metrics, and actions."""
    ns = await get_namespace_or_404(session, slug)
    return await discover_catalog(session, ns.id, domain_tag=domain, view_slug=view)


@router.get("/api/v1/namespaces/{slug}/schema/show/{name}")
async def api_schema_show(
    slug: str,
    name: str,
    hops: int = 1,
    include_groundings: bool = False,
    kind: str = "auto",
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """L1/L2 progressive inspection: show one published object (with relations, operators, actions), operator, metric, or action."""
    ns = await get_namespace_or_404(session, slug)
    return await show_schema_entity(
        session, ns.id, name=name, hops=hops, include_groundings=include_groundings, kind=kind
    )


@router.get("/api/v1/namespaces/{slug}/schema/operator/{operator_ref:path}")
async def api_schema_operator(
    slug: str,
    operator_ref: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """L2 progressive inspection: show full input contract & probe health of a read-only Query Operator."""
    from ontopulse.retrieval.query_operators import describe_query_operator

    ns = await get_namespace_or_404(session, slug)
    return await describe_query_operator(session, ns.id, operator_ref)


@router.get("/api/v1/namespaces/{slug}/schema/action/{name}")
async def api_schema_action(
    slug: str,
    name: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """L2 progressive inspection: show full parameter schema, risk level, and guardrails of a write Action."""
    ns = await get_namespace_or_404(session, slug)
    return await show_schema_entity(session, ns.id, name=name, kind="action")


class ResolveRequest(BaseModel):
    domain: str | None = None
    intent: str = Field(..., min_length=1)
    execute_if_fast: bool = True
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/v1/namespaces/{slug}/resolve")
async def api_resolve_intent(
    slug: str,
    body: ResolveRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Fast-Path First resolver: metric / verified multi-protocol recipe hit or single-shot Context Pack."""
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await resolve_intent(
        session,
        ns.id,
        intent=body.intent,
        execute_if_fast=body.execute_if_fast,
        params=body.params,
        domain=body.domain,
        grant=grant,
    )


class ObjectQueryRequest(BaseModel):
    cursor: str | int | None = None
    rollup: dict[str, Any] | None = None
    class_name: str = Field(..., min_length=1)
    filters: dict[str, Any] = Field(default_factory=dict)
    fields: list[str] | None = None
    limit: int = Field(default=20, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=10000000)


@router.post("/api/v1/namespaces/{slug}/query/object")
async def api_query_object(
    slug: str,
    body: ObjectQueryRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Protocol-transparent ontology object query across DB, REST API (GET/POST), and External MCP with auto PII redaction."""
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await query_ontology_object(
        session,
        ns.id,
        class_name=body.class_name,
        filters=body.filters,
        fields=body.fields,
        offset=body.offset,
        cursor=body.cursor,
        rollup=body.rollup,
        limit=body.limit,
        grant=grant,
    )


class RelationQueryRequest(BaseModel):
    source_class: str = Field(..., min_length=1)
    relation_name: str = Field(..., min_length=1)
    source_ids: list[Any] | None = None
    source_filters: dict[str, Any] | None = None
    direction: str = Field(default="auto", pattern=r"^(auto|outgoing|incoming)$")
    target_filters: dict[str, Any] | None = None
    target_fields: list[str] | None = None
    limit: int = Field(default=50, ge=1, le=200)


@router.post("/api/v1/namespaces/{slug}/query/relation")
async def api_query_relation(
    slug: str,
    body: RelationQueryRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Executable instance-level graph traversal along a published OntologyRelation."""
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await traverse_relation_instances(
        session,
        ns.id,
        source_class=body.source_class,
        relation_name=body.relation_name,
        source_ids=body.source_ids,
        source_filters=body.source_filters,
        direction=body.direction,
        target_filters=body.target_filters,
        target_fields=body.target_fields,
        limit=body.limit,
        grant=grant,
    )


class OperatorQueryRequest(BaseModel):
    operator: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    fields: list[str] | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=10000000)


@router.post("/api/v1/namespaces/{slug}/query/operator")
async def api_query_operator(
    slug: str,
    body: OperatorQueryRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Execute a published read-only Query Operator (logs, code search, metrics time-series, MCP read tools)."""
    from ontopulse.retrieval.query_operators import execute_query_operator

    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await execute_query_operator(
        session,
        ns.id,
        operator_ref=body.operator,
        params=body.params,
        fields=body.fields,
        limit=body.limit,
        offset=body.offset,
        grant=grant,
    )


class MetricQueryRequest(BaseModel):
    metric: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/v1/namespaces/{slug}/query/metric")
async def api_query_metric(
    slug: str,
    body: MetricQueryRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Execute a published first-class GovernedMetric directly by name or synonym."""
    from ontopulse.retrieval.query_operators import execute_governed_metric

    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await execute_governed_metric(
        session,
        ns.id,
        metric_name=body.metric,
        params=body.params,
        grant=grant,
    )


class ActionExecRequest(BaseModel):
    decision_token: str | None = None
    note: str = Field(default="", max_length=500)
    request_id: str | None = None
    action_name: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: StrictBool = False
    submit: StrictBool = False
    resume: StrictBool = False


@router.post("/api/v1/namespaces/{slug}/exec/action")
async def api_exec_action(
    request: Request,
    slug: str,
    body: ActionExecRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Execute a governed OntologyAction transparently over REST API or External MCP."""
    ns = await get_namespace_or_404(session, slug)
    await _resolve_optional_grant(session, ns.id, _extract_grant_header(x_grant_key, authorization))
    result = await execute_ontology_action(
        session,
        ns.id,
        action_name=body.action_name,
        params=body.params,
        dry_run=body.dry_run,
        submit_request=body.submit,
        resume=body.resume,
        request_id=body.request_id,
        decision_token=body.decision_token,
        note=body.note,
    )
    request.state.action_log = {
        "stage": "preview" if body.dry_run else "submit" if body.submit else "execute",
        "outcome": result.get("state") or ("pending" if result["ok"] else "blocked"),
        "request_id": result.get("request_id") or (body.request_id or "")[:36],
    }
    return result


@router.post("/api/v1/namespaces/{slug}/retrieve/search")
async def api_search_ontology(
    slug: str,
    body: SearchRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await search_ontology(
        session,
        ns.id,
        body.query,
        domain_tag=body.domain_tag,
        view_slug=body.view,
        limit=body.limit,
    )


class TraverseRequest(BaseModel):
    start_class_name: str
    max_hops: int = Field(default=2, ge=1, le=4)


@router.post("/api/v1/namespaces/{slug}/retrieve/traverse")
async def api_traverse_ontology(
    slug: str,
    body: TraverseRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await traverse_ontology(session, ns.id, body.start_class_name, body.max_hops)


class AskRequest(BaseModel):
    domain: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    question: str = Field(..., min_length=1)


@router.post("/api/v1/namespaces/{slug}/retrieve/ask")
async def api_agentic_retrieve(
    slug: str,
    body: AskRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await agentic_retrieve(
        session, ns.id, body.question, grant=grant, params=body.params, domain=body.domain
    )


class SqlExecuteRequest(BaseModel):
    sql: str = Field(..., min_length=1)
    max_rows: int = Field(default=100, ge=1, le=1000)


@router.post("/api/v1/namespaces/{slug}/retrieve/sql")
async def api_execute_sql(
    slug: str,
    body: SqlExecuteRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(
        session, ns.id, _extract_grant_header(x_grant_key, authorization)
    )
    return await execute_federated_sql(
        session, ns.id, body.sql, grant=grant, max_rows=body.max_rows
    )


# ---------------------------------------------------------------------------
# Standard HTTP JSON-RPC 2.0 MCP Endpoint (/api/v1/mcp & /api/v1/namespaces/{slug}/mcp)
# ---------------------------------------------------------------------------


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: int | str | None = 1
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


async def _handle_mcp_jsonrpc(
    req: JsonRpcRequest,
    session: AsyncSession,
    *,
    request: Request,
    bound_namespace_slug: str | None = None,
    bound_grant_key: str | None = None,
) -> dict[str, Any]:
    if req.method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {
                    "name": f"onto-pulse:{bound_namespace_slug}"
                    if bound_namespace_slug
                    else "onto-pulse",
                    "version": "0.1.0",
                },
                "capabilities": {"tools": {}, "resources": {}},
                "instructions": (
                    "Follow progressive disclosure: start with `onto_resolve` (L0 fast-path). "
                    "If `matched_playbooks` are returned, call `onto_playbook_show` to read the complete scenario Playbook before acting. "
                    "Use `onto_schema_discover` -> `onto_schema_show` to inspect objects, relations, read-only operators, actions, and wiki pointers; "
                    "call `onto_schema_wiki` when you need full concept definitions or edge-case semantics. "
                    "Read data via `onto_query_object` / `onto_query_relation` / `onto_query_operator` / `onto_query_metric`. "
                    "Only use `onto_exec_action` for controlled state-changing writes (always preview with dry_run first)."
                ),
            },
        }
    if req.method == "resources/list":
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "result": {
                "resources": [
                    {
                        "uri": "ontopulse://skill/consume",
                        "name": "onto-consume",
                        "description": "Progressive-disclosure consumer skill for onto-pulse",
                        "mimeType": "text/markdown",
                    }
                ]
            },
        }
    if req.method == "resources/read":
        uri = str(req.params.get("uri") or "")
        if uri == "ontopulse://skill/consume":
            from ontopulse.cli.skills import SKILLS_CATALOG

            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": SKILLS_CATALOG["onto-consume"]["content"],
                        }
                    ]
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
        }
    if req.method == "tools/list":
        tools = PROGRESSIVE_MCP_TOOL_SPECS if bound_namespace_slug else MCP_TOOL_SPECS
        if bound_grant_key:
            from ontopulse.core.auth import profile_id

            current = (
                await session.get(GrantProfile, profile_id.get()) if profile_id.get() else None
            )
            if not current or not current.mcp_actions:
                tools = [
                    t for t in tools if t["name"] not in ("onto_exec_action", "onto_action_request")
                ]
        return {"jsonrpc": "2.0", "id": req.id, "result": {"tools": tools}}
    if req.method == "tools/call":
        tool_name = str(req.params.get("name", ""))
        arguments = dict(req.params.get("arguments") or {})
        allowed_progressive = {t["name"] for t in PROGRESSIVE_MCP_TOOL_SPECS} | {"onto_catalog"}
        if bound_grant_key and tool_name not in allowed_progressive:
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {"code": -32601, "message": "Tool not available"},
            }
        if (
            bound_namespace_slug
            and arguments.get("namespace_slug", bound_namespace_slug) != bound_namespace_slug
        ):
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {"code": -32003, "message": "Workspace mismatch"},
            }
        if bound_namespace_slug:
            arguments["namespace_slug"] = bound_namespace_slug
        if bound_grant_key and arguments.get("grant_api_key", bound_grant_key) != bound_grant_key:
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {"code": -32003, "message": "Credential mismatch"},
            }
        if bound_grant_key:
            arguments["grant_api_key"] = bound_grant_key
        try:
            data = await dispatch_mcp_tool(session, tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}
                    ],
                    "structuredContent": data,
                },
            }
        except HTTPException as exc:
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {
                    "code": -32003 if exc.status_code == 403 else -32602,
                    "message": exc.detail,
                },
            }
        except PermissionError as exc:
            return {"jsonrpc": "2.0", "id": req.id, "error": {"code": -32003, "message": str(exc)}}
        except Exception:
            await session.rollback()
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {"code": -32602, "message": "无法执行工具，请检查参数与授权"},
            }
        finally:
            if log := session.info.get("action_log"):
                request.state.action_log = log

    return {
        "jsonrpc": "2.0",
        "id": req.id,
        "error": {"code": -32601, "message": f"Method not found: {req.method}"},
    }


@router.post("/api/v1/mcp")
async def mcp_jsonrpc_endpoint(
    request: Request,
    req: JsonRpcRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Global HTTP JSON-RPC 2.0 MCP endpoint supporting initialize, tools/list, and tools/call."""
    header_key = _extract_grant_header(x_grant_key, authorization)
    return await _handle_mcp_jsonrpc(
        req,
        session,
        request=request,
        bound_namespace_slug=getattr(request.state, "grant_slug", None),
        bound_grant_key=header_key,
    )


@router.post("/api/v1/namespaces/{slug}/mcp")
async def scoped_mcp_jsonrpc_endpoint(
    request: Request,
    slug: str,
    req: JsonRpcRequest,
    x_grant_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Workspace-scoped progressive-disclosure MCP endpoint: pre-binds namespace_slug and X-Grant-Key/Bearer automatically."""
    await get_namespace_or_404(session, slug)
    header_key = _extract_grant_header(x_grant_key, authorization)
    return await _handle_mcp_jsonrpc(
        req, session, request=request, bound_namespace_slug=slug, bound_grant_key=header_key
    )
