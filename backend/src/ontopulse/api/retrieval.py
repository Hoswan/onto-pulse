"""Retrieval (Search, Traverse, 3-Tier Ask, Federated SQL) and HTTP JSON-RPC MCP endpoints."""

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.mcp_server.server import MCP_TOOL_SPECS, dispatch_mcp_tool
from ontopulse.models.orm import GrantProfile
from ontopulse.retrieval.engine import agentic_retrieve, search_ontology, traverse_ontology
from ontopulse.retrieval.federated_sql import execute_federated_sql

router = APIRouter(tags=["retrieval-and-mcp"])


async def _resolve_optional_grant(
    session: AsyncSession, namespace_id: Any, grant_key: str | None
) -> GrantProfile | None:
    if not grant_key:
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


class SearchRequest(BaseModel):
    query: str = ""
    domain_tag: str | None = None
    limit: int = Field(default=10, ge=1, le=50)


@router.post("/api/v1/namespaces/{slug}/retrieve/search")
async def api_search_ontology(
    slug: str,
    body: SearchRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await search_ontology(session, ns.id, body.query, body.domain_tag, body.limit)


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
    question: str = Field(..., min_length=1)


@router.post("/api/v1/namespaces/{slug}/retrieve/ask")
async def api_agentic_retrieve(
    slug: str,
    body: AskRequest,
    x_grant_key: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(session, ns.id, x_grant_key)
    return await agentic_retrieve(session, ns.id, body.question, grant=grant)


class SqlExecuteRequest(BaseModel):
    sql: str = Field(..., min_length=1)
    max_rows: int = Field(default=100, ge=1, le=1000)


@router.post("/api/v1/namespaces/{slug}/retrieve/sql")
async def api_execute_sql(
    slug: str,
    body: SqlExecuteRequest,
    x_grant_key: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    grant = await _resolve_optional_grant(session, ns.id, x_grant_key)
    return await execute_federated_sql(session, ns.id, body.sql, grant=grant, max_rows=body.max_rows)


# ---------------------------------------------------------------------------
# Standard HTTP JSON-RPC 2.0 MCP Endpoint (/api/v1/mcp)
# ---------------------------------------------------------------------------


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: int | str | None = 1
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/v1/mcp")
async def mcp_jsonrpc_endpoint(
    req: JsonRpcRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """HTTP JSON-RPC 2.0 MCP endpoint supporting initialize, tools/list, and tools/call."""
    if req.method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "onto-pulse", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            },
        }
    if req.method == "tools/list":
        return {"jsonrpc": "2.0", "id": req.id, "result": {"tools": MCP_TOOL_SPECS}}
    if req.method == "tools/call":
        tool_name = str(req.params.get("name", ""))
        arguments = dict(req.params.get("arguments") or {})
        try:
            data = await dispatch_mcp_tool(session, tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}],
                    "structuredContent": data,
                },
            }
        except PermissionError as exc:
            return {"jsonrpc": "2.0", "id": req.id, "error": {"code": -32003, "message": str(exc)}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req.id, "error": {"code": -32602, "message": str(exc)}}

    return {
        "jsonrpc": "2.0",
        "id": req.id,
        "error": {"code": -32601, "message": f"Method not found: {req.method}"},
    }
