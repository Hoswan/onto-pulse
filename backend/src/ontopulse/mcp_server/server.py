"""Standard MCP Server exposing onto-pulse's 5 enterprise tools via stdio & HTTP JSON-RPC.

Tools exposed:
1. onto_search       - Semantic & domain search over published ontology classes & groundings
2. onto_traverse     - Multi-hop relationship traversal with JOIN hints
3. onto_retrieve     - 3-Tier deterministic retrieval (Metrics -> Ontology SQL -> GraphRAG)
4. onto_execute_sql  - Firewall-guarded zero-copy federated DuckDB read-only SQL
5. onto_report_trace - Self-learning feedback loop trace submission
"""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server import MCPServer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.config import get_settings
from ontopulse.core.database import get_session_factory
from ontopulse.core.security import sha256_text
from ontopulse.evaluation.trace_miner import record_agent_trace
from ontopulse.mcp_server.actions import REQUEST_SPEC, Execute, action_tool
from ontopulse.models.orm import GrantProfile, Namespace
from ontopulse.retrieval.engine import agentic_retrieve, search_ontology, traverse_ontology
from ontopulse.retrieval.federated_sql import execute_federated_sql
from ontopulse.retrieval.resolver import (
    discover_catalog,
    query_ontology_object,
    resolve_intent,
    show_schema_entity,
)

MCP_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "onto_search",
        "description": "Search published enterprise ontology classes, properties, enums, and grounding anchors.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace_slug": {"type": "string"},
                "query": {"type": "string"},
                "domain_tag": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
                "detail": {"type": "string", "enum": ["summary", "full"], "default": "summary"},
            },
            "required": ["namespace_slug", "query"],
        },
    },
    {
        "name": "onto_traverse",
        "description": "Traverse multi-hop ontology relationships starting from an entity class.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace_slug": {"type": "string"},
                "start_class_name": {"type": "string"},
                "max_hops": {"type": "integer", "default": 2},
            },
            "required": ["namespace_slug", "start_class_name"],
        },
    },
    {
        "name": "onto_retrieve",
        "description": "Grounded enterprise context retrieval (Metrics -> Federated Query -> GraphRAG) with citations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace_slug": {"type": "string"},
                "question": {"type": "string"},
                "grant_api_key": {"type": "string"},
                "detail": {"type": "string", "enum": ["summary", "full"], "default": "summary"},
            },
            "required": ["namespace_slug", "question"],
        },
    },
    {
        "name": "onto_execute_sql",
        "description": "Execute read-only federated SQL across connected enterprise data sources protected by AST SQL Firewall.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace_slug": {"type": "string"},
                "sql": {"type": "string"},
                "grant_api_key": {"type": "string"},
                "max_rows": {"type": "integer", "default": 100},
            },
            "required": ["namespace_slug", "sql"],
        },
    },
    {
        "name": "onto_report_trace",
        "description": "Report an agent execution trace and optional human correction to feed the onto-pulse self-learning feedback loop.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace_slug": {"type": "string"},
                "question": {"type": "string"},
                "answer": {"type": "string"},
                "sql_executed": {"type": "string"},
                "feedback_signal": {"type": "string", "default": "neutral"},
                "correction_note": {"type": "string"},
                "agent_name": {"type": "string", "default": "mcp-client"},
                "session_id": {"type": "string"},
            },
            "required": ["namespace_slug", "question"],
        },
    },
]

# Progressive-disclosure, protocol-transparent consumer MCP toolset (pre-bound to workspace & grant header)
PROGRESSIVE_MCP_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "onto_resolve",
        "description": "[L0 Fast-Path] Resolve a business intent in 1 step: hits governed metrics or verified multi-protocol recipes directly; on miss returns a compact starter Context Pack without multi-turn exploration.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "description": "Natural-language business question or task intent",
                },
                "domain": {"type": "string"},
                "execute_if_fast": {"type": "boolean", "default": True},
                "params": {"type": "object", "default": {}},
            },
            "required": ["intent"],
        },
    },
    {
        "name": "onto_schema_discover",
        "description": "[L1 Discovery] Compact catalog of published business objects, semantic views, read-only query operators, governed metrics, and write actions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain_tag": {"type": "string"},
                "view": {"type": "string", "description": "Optional OntologyView slug to scope discovery"},
            },
            "required": [],
        },
    },
    {
        "name": "onto_schema_show",
        "description": "[L2 Inspect] Inspect one business object (properties, query_contract, executable relations, bound read-only operators, write actions), a read-only operator (`Object.op`), a metric, or a write action.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "kind": {
                    "type": "string",
                    "enum": ["auto", "object", "operator", "action", "metric"],
                    "default": "auto",
                },
                "hops": {"type": "integer", "default": 1},
            },
            "required": ["name"],
        },
    },
    {
        "name": "onto_query_object",
        "description": "[L2 Read Object] Query a published business object using structured filters (eq/ne/in/contains/starts_with/like/gt/gte/lt/lte/is_null). Underlying DB/REST/MCP routing and PII redaction are handled transparently.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "class_name": {"type": "string"},
                "filters": {"type": "object", "default": {}},
                "cursor": {"type": ["string", "integer"]},
                "rollup": {"type": "object"},
                "fields": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 20, "maximum": 200},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["class_name"],
        },
    },
    {
        "name": "onto_query_relation",
        "description": "[L2 Graph Hop] Traverse instances along a published OntologyRelation (foreign_key, bridge resolver, or adjacent API) from source_ids or source_filters to related target instances.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_class": {"type": "string"},
                "relation_name": {"type": "string"},
                "source_ids": {"type": "array", "items": {}},
                "source_filters": {"type": "object"},
                "direction": {"type": "string", "enum": ["auto", "outgoing", "incoming"], "default": "auto"},
                "target_filters": {"type": "object"},
                "target_fields": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 50, "maximum": 200},
            },
            "required": ["source_class", "relation_name"],
        },
    },
    {
        "name": "onto_query_operator",
        "description": "[L2 Read Operator] Execute a published read-only Query Operator (logs, code search, monitoring metrics, MCP read tools) with typed params and structured error taxonomy. Always read-only, no approval required.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "operator": {
                    "type": "string",
                    "description": "Qualified `<Object>.<operator>` or unqualified operator name / alias",
                },
                "params": {"type": "object", "default": {}},
                "fields": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 50, "maximum": 200},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["operator"],
        },
    },
    {
        "name": "onto_query_metric",
        "description": "[L2 Read Metric] Execute a published first-class GovernedMetric directly by name or synonym.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "params": {"type": "object", "default": {}},
            },
            "required": ["metric"],
        },
    },
    {
        "name": "onto_playbook_search",
        "description": "[L0/L1 Playbook] Search whole-document scenario Playbooks by intent/symptom. Returns compact Playbook cards (never fragmented chunks). Follow up with onto_playbook_show to read the complete Playbook.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "view": {"type": "string"},
                "limit": {"type": "integer", "default": 5, "maximum": 20},
            },
            "required": ["query"],
        },
    },
    {
        "name": "onto_playbook_show",
        "description": "[L1 Playbook Full] Read the complete, untruncated Markdown, structured steps, and bound ontology elements of a Playbook by slug.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string"},
            },
            "required": ["slug"],
        },
    },
    {
        "name": "onto_schema_wiki",
        "description": "[L1 Concept Wiki Full] Read the complete, untruncated Concept Wiki for an Object, Relation, Query Operator, Metric, or Action on demand (use after noticing wiki pointers in onto_schema_show).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Object, Relation, `<Object>.<operator>`, Metric, or Action name/alias",
                },
                "kind": {
                    "type": "string",
                    "enum": ["auto", "object", "relation", "operator", "metric", "action"],
                    "default": "auto",
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "onto_retrieve",
        "description": "[L2 Read Fallback] Ask a natural-language question routed across governed metrics, ontology queries, and documents. Use detail='summary' (default) to save tokens or 'full' for execution trace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "params": {"type": "object"},
                "domain": {"type": "string"},
                "detail": {"type": "string", "enum": ["summary", "full"], "default": "summary"},
            },
            "required": ["question"],
        },
    },
    {
        "name": "onto_exec_action",
        "description": "[L3 Controlled Write] Execute a governed write action. Use exactly one of dry_run (preview/plan), submit (formal request), or request_id (execute after approval). Optional resume delegates execution to worker upon approval.",
        "inputSchema": Execute.model_json_schema(),
    },
    REQUEST_SPEC,
    {
        "name": "onto_report_trace",
        "description": "[Feedback] Report a verified experience, multi-step tool trace (for Playbook distillation), or correction note into onto-pulse's governed learning loop.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "answer": {"type": "string"},
                "tools_called": {"type": "array", "items": {"type": "object"}},
                "retrieved_entities": {"type": "array", "items": {"type": "string"}},
                "feedback_signal": {"type": "string", "default": "positive"},
                "correction_note": {"type": "string"},
                "agent_name": {"type": "string", "default": "mcp-client"},
            },
            "required": ["question"],
        },
    },
]


async def _resolve_ns_and_grant(
    session: AsyncSession,
    namespace_slug: str,
    grant_api_key: str | None = None,
) -> tuple[Namespace, GrantProfile | None]:
    ns = await session.scalar(select(Namespace).where(Namespace.slug == namespace_slug))
    if ns is None:
        raise ValueError(f"Namespace '{namespace_slug}' not found")
    grant: GrantProfile | None = None
    if grant_api_key:
        key_hash = sha256_text(grant_api_key)
        grant = await session.scalar(
            select(GrantProfile).where(
                GrantProfile.namespace_id == ns.id,
                GrantProfile.api_key_hash == key_hash,
                GrantProfile.is_active.is_(True),
            )
        )
        if grant is None or grant.role == "runtime":
            raise PermissionError("Invalid or inactive grant_api_key for this namespace")
    return ns, grant


async def dispatch_mcp_tool(
    session: AsyncSession,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute one of the onto-pulse MCP tools inside a transactional AsyncSession."""
    from ontopulse.retrieval.query_operators import execute_governed_metric, execute_query_operator
    from ontopulse.retrieval.resolver import traverse_relation_instances

    ns_slug = str(arguments.get("namespace_slug", ""))
    grant_key = arguments.get("grant_api_key")
    ns, grant = await _resolve_ns_and_grant(session, ns_slug, grant_key)

    if tool_name == "onto_resolve":
        return await resolve_intent(
            session,
            ns.id,
            domain=arguments.get("domain"),
            intent=str(arguments.get("intent") or arguments.get("question") or ""),
            execute_if_fast=bool(arguments.get("execute_if_fast", True)),
            params=arguments.get("params") or {},
            grant=grant,
        )
    if tool_name in ("onto_schema_discover", "onto_catalog"):
        return await discover_catalog(
            session,
            ns.id,
            domain_tag=arguments.get("domain_tag"),
            view_slug=arguments.get("view"),
        )
    if tool_name == "onto_schema_show":
        return await show_schema_entity(
            session,
            ns.id,
            name=str(arguments["name"]),
            hops=int(arguments.get("hops", 1)),
            include_groundings=False,
            kind=str(arguments.get("kind", "auto")),
        )
    if tool_name == "onto_query_object":
        return await query_ontology_object(
            session,
            ns.id,
            class_name=str(arguments["class_name"]),
            filters=arguments.get("filters") or {},
            fields=arguments.get("fields"),
            offset=int(arguments.get("offset", 0)),
            cursor=arguments.get("cursor"),
            rollup=arguments.get("rollup"),
            limit=int(arguments.get("limit", 20)),
            grant=grant,
        )
    if tool_name == "onto_query_relation":
        return await traverse_relation_instances(
            session,
            ns.id,
            source_class=str(arguments["source_class"]),
            relation_name=str(arguments["relation_name"]),
            source_ids=arguments.get("source_ids"),
            source_filters=arguments.get("source_filters"),
            direction=str(arguments.get("direction", "auto")),
            target_filters=arguments.get("target_filters"),
            target_fields=arguments.get("target_fields"),
            limit=int(arguments.get("limit", 50)),
            grant=grant,
        )
    if tool_name == "onto_query_operator":
        return await execute_query_operator(
            session,
            ns.id,
            operator_ref=str(arguments["operator"]),
            params=arguments.get("params") or {},
            fields=arguments.get("fields"),
            limit=int(arguments.get("limit", 50)),
            offset=int(arguments.get("offset", 0)),
            grant=grant,
        )
    if tool_name == "onto_query_metric":
        return await execute_governed_metric(
            session,
            ns.id,
            metric_name=str(arguments["metric"]),
            params=arguments.get("params") or {},
            grant=grant,
        )
    if tool_name in ("onto_exec_action", "onto_action_request"):
        return await action_tool(session, ns, grant, tool_name, arguments)
    if tool_name == "onto_search":
        res = await search_ontology(
            session,
            ns.id,
            query=str(arguments.get("query", "")),
            domain_tag=arguments.get("domain_tag"),
            limit=int(arguments.get("limit", 10)),
        )
        if str(arguments.get("detail", "full")).lower() == "summary":
            return {
                "query": res["query"],
                "count": res["count"],
                "entities": [
                    {
                        "name": e["name"],
                        "display_name": e["display_name"],
                        "domain_tag": e["domain_tag"],
                        "queryable": e["is_mapped"],
                        "summary": (e["description"] or "")[:140],
                        "property_names": [p["name"] for p in e["properties"]],
                    }
                    for e in res["entities"]
                ],
            }
        return res
    if tool_name == "onto_traverse":
        return await traverse_ontology(
            session,
            ns.id,
            start_class_name=str(arguments["start_class_name"]),
            max_hops=int(arguments.get("max_hops", 2)),
        )
    if tool_name == "onto_retrieve":
        res = await agentic_retrieve(
            session,
            ns.id,
            question=str(arguments["question"]),
            params=arguments.get("params"),
            domain=arguments.get("domain"),
            grant=grant,
        )
        if str(arguments.get("detail", "full")).lower() == "summary":
            compact: dict[str, Any] = {
                "tier": res.get("tier"),
                "scope": res.get("scope"),
                "incomplete": bool(res.get("incomplete")),
                "ok": res.get("ok", True),
                "answer": res.get("answer"),
                "latency_ms": res.get("latency_ms"),
                "citations": res.get("citations") or [],
            }
            if res.get("data") is not None:
                compact["data"] = res["data"]
            return compact
        return res
    if tool_name == "onto_execute_sql":
        return await execute_federated_sql(
            session,
            ns.id,
            sql=str(arguments["sql"]),
            grant=grant,
            max_rows=int(arguments.get("max_rows", 100)),
        )
    if tool_name == "onto_playbook_search":
        from ontopulse.retrieval.playbooks import search_playbooks

        return await search_playbooks(
            session,
            ns.id,
            query=str(arguments.get("query") or ""),
            view_slug=arguments.get("view"),
            limit=int(arguments.get("limit", 5)),
        )
    if tool_name == "onto_playbook_show":
        from ontopulse.retrieval.playbooks import show_playbook

        return await show_playbook(session, ns.id, slug=str(arguments["slug"]))
    if tool_name == "onto_schema_wiki":
        from ontopulse.retrieval.playbooks import get_wiki_full_for_target

        return await get_wiki_full_for_target(
            session,
            ns.id,
            target_ref=str(arguments["name"]),
            target_kind=str(arguments.get("kind", "auto")),
        )
    if tool_name == "onto_report_trace":
        tr = await record_agent_trace(
            session,
            ns.id,
            question=str(arguments["question"]),
            answer=str(arguments.get("answer", "")),
            sql_executed=arguments.get("sql_executed"),
            tools_called=arguments.get("tools_called"),
            retrieved_entities=arguments.get("retrieved_entities"),
            feedback_signal=str(arguments.get("feedback_signal", "neutral")),
            correction_note=str(arguments.get("correction_note", "")),
            agent_name=str(arguments.get("agent_name", "mcp-client")),
            session_id=str(arguments.get("session_id", "")),
        )
        return {"ok": True, "trace_id": str(tr.id)}

    raise ValueError(f"Unknown MCP tool: {tool_name}")


def create_mcp_server() -> MCPServer:
    """Create a standard MCPServer instance for stdio / Claude Code / Cursor integration."""
    mcp = MCPServer("onto-pulse")

    async def _run_with_session(tool_name: str, args: dict[str, Any]) -> str:
        bound = os.environ.get("ONTOPULSE_WORKSPACE", "")
        if bound and args.get("namespace_slug", bound) != bound:
            raise PermissionError("Workspace mismatch")
        key = os.environ.get("ONTOPULSE_GRANT_KEY", "")
        if key:
            args["grant_api_key"] = key
        if get_settings().admin_token and not key:
            raise PermissionError("请通过环境提供工作空间密钥")
        factory = get_session_factory()
        from ontopulse.core.auth import actor, objects, profile_id
        from ontopulse.models.orm import AuditEntry

        async with factory() as session:
            names: list[str] = []
            token = objects.set(names)
            try:
                ns, grant = await _resolve_ns_and_grant(
                    session, args["namespace_slug"], args.get("grant_api_key")
                )
                a = actor.set("grant:" + str(grant.id) if grant else "local")
                g = profile_id.set(grant.id if grant else None)
                try:
                    result = await dispatch_mcp_tool(session, tool_name, args)
                finally:
                    actor.reset(a)
                    profile_id.reset(g)
                session.add(
                    AuditEntry(
                        workspace=ns.slug,
                        actor="grant:" + str(grant.id) if grant else "local",
                        operation="stdio " + tool_name,
                        detail={"objects": names, **session.info.get("action_log", {})},
                        status=200 if result.get("ok", True) else 422,
                    )
                )
                await session.commit()
                return json.dumps(result, ensure_ascii=False, default=str)
            finally:
                objects.reset(token)

    @mcp.tool()
    async def onto_exec_action(
        namespace_slug: str,
        action_name: str,
        params: dict[str, Any] | None = None,
        decision_token: str | None = None,
        request_id: str | None = None,
        dry_run: bool = False,
        submit: bool = False,
        resume: bool = False,
        note: str = "",
    ) -> str:
        """Use one of dry_run (preview), submit (formal), or request_id (execution). Optional resume authorizes execution on approval."""
        return await _run_with_session(
            "onto_exec_action",
            dict(
                namespace_slug=namespace_slug,
                action_name=action_name,
                params=params or {},
                decision_token=decision_token,
                request_id=request_id,
                dry_run=dry_run,
                submit=submit,
                resume=resume,
                note=note,
            ),
        )

    @mcp.tool()
    async def onto_action_request(
        namespace_slug: str,
        operation: str,
        request_id: str | None = None,
        note: str = "",
        receipt: str = "",
    ) -> str:
        """List inbox or mine, check status, approve, reject, audit, or reconcile by request_id."""
        return await _run_with_session(
            "onto_action_request",
            dict(
                namespace_slug=namespace_slug,
                operation=operation,
                request_id=request_id,
                note=note,
                receipt=receipt,
            ),
        )

    @mcp.tool()
    async def onto_catalog(namespace_slug: str, domain_tag: str | None = None) -> str:
        """Discover business objects and metrics."""
        return await _run_with_session(
            "onto_catalog", {"namespace_slug": namespace_slug, "domain_tag": domain_tag}
        )

    @mcp.tool()
    async def onto_schema_show(namespace_slug: str, name: str, hops: int = 1) -> str:
        """Inspect one governed object."""
        return await _run_with_session(
            "onto_schema_show", {"namespace_slug": namespace_slug, "name": name, "hops": hops}
        )

    @mcp.tool()
    async def onto_resolve(
        namespace_slug: str,
        intent: str,
        execute_if_fast: bool = True,
        params: dict[str, Any] | None = None,
    ) -> str:
        """Try verified answers first, otherwise request business context."""
        return await _run_with_session(
            "onto_resolve",
            {
                "namespace_slug": namespace_slug,
                "intent": intent,
                "execute_if_fast": execute_if_fast,
                "params": params,
            },
        )

    @mcp.tool()
    async def onto_query_object(
        namespace_slug: str,
        class_name: str,
        filters: dict[str, Any] | None = None,
        fields: list[str] | None = None,
        limit: int = 20,
        offset: int = 0,
        cursor: str | int | None = None,
        rollup: dict[str, Any] | None = None,
    ) -> str:
        """Read one page. Follow next_offset until has_more is false."""
        return await _run_with_session(
            "onto_query_object",
            {
                "namespace_slug": namespace_slug,
                "class_name": class_name,
                "filters": filters,
                "fields": fields,
                "limit": limit,
                "offset": offset,
                "cursor": cursor,
                "rollup": rollup,
            },
        )

    @mcp.tool()
    async def onto_schema_discover(
        namespace_slug: str,
        domain_tag: str | None = None,
        view: str | None = None,
    ) -> str:
        """L1 compact discovery of published objects, views, read-only query operators, metrics, and actions."""
        return await _run_with_session(
            "onto_schema_discover",
            {"namespace_slug": namespace_slug, "domain_tag": domain_tag, "view": view},
        )

    @mcp.tool()
    async def onto_query_relation(
        namespace_slug: str,
        source_class: str,
        relation_name: str,
        source_ids: list[Any] | None = None,
        source_filters: dict[str, Any] | None = None,
        direction: str = "auto",
        target_filters: dict[str, Any] | None = None,
        target_fields: list[str] | None = None,
        limit: int = 50,
    ) -> str:
        """Traverse instances along a published OntologyRelation (foreign_key, bridge resolver, or adjacent API)."""
        return await _run_with_session(
            "onto_query_relation",
            {
                "namespace_slug": namespace_slug,
                "source_class": source_class,
                "relation_name": relation_name,
                "source_ids": source_ids,
                "source_filters": source_filters,
                "direction": direction,
                "target_filters": target_filters,
                "target_fields": target_fields,
                "limit": limit,
            },
        )

    @mcp.tool()
    async def onto_query_operator(
        namespace_slug: str,
        operator: str,
        params: dict[str, Any] | None = None,
        fields: list[str] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> str:
        """Execute a published read-only Query Operator (logs, code search, monitoring metrics, MCP read tools)."""
        return await _run_with_session(
            "onto_query_operator",
            {
                "namespace_slug": namespace_slug,
                "operator": operator,
                "params": params or {},
                "fields": fields,
                "limit": limit,
                "offset": offset,
            },
        )

    @mcp.tool()
    async def onto_query_metric(
        namespace_slug: str,
        metric: str,
        params: dict[str, Any] | None = None,
    ) -> str:
        """Execute a published first-class GovernedMetric directly by name or synonym."""
        return await _run_with_session(
            "onto_query_metric",
            {"namespace_slug": namespace_slug, "metric": metric, "params": params or {}},
        )

    @mcp.tool()
    async def onto_search(
        namespace_slug: str, query: str, domain_tag: str | None = None, limit: int = 10
    ) -> str:
        """Search published enterprise ontology classes, properties, and groundings."""
        return await _run_with_session(
            "onto_search",
            {
                "namespace_slug": namespace_slug,
                "query": query,
                "domain_tag": domain_tag,
                "limit": limit,
            },
        )

    @mcp.tool()
    async def onto_traverse(namespace_slug: str, start_class_name: str, max_hops: int = 2) -> str:
        """Traverse multi-hop ontology relationships starting from a business class."""
        return await _run_with_session(
            "onto_traverse",
            {
                "namespace_slug": namespace_slug,
                "start_class_name": start_class_name,
                "max_hops": max_hops,
            },
        )

    @mcp.tool()
    async def onto_retrieve(
        namespace_slug: str,
        question: str,
        grant_api_key: str | None = None,
        params: dict[str, Any] | None = None,
        domain: str | None = None,
    ) -> str:
        """3-Tier grounded context retrieval (Metrics -> Ontology SQL -> GraphRAG) with citations."""
        return await _run_with_session(
            "onto_retrieve",
            {
                "namespace_slug": namespace_slug,
                "question": question,
                "params": params,
                "domain": domain,
                "grant_api_key": grant_api_key,
            },
        )

    @mcp.tool()
    async def onto_execute_sql(
        namespace_slug: str, sql: str, grant_api_key: str | None = None, max_rows: int = 100
    ) -> str:
        """Execute AST-firewall-guarded read-only federated SQL over connected data sources."""
        return await _run_with_session(
            "onto_execute_sql",
            {
                "namespace_slug": namespace_slug,
                "sql": sql,
                "grant_api_key": grant_api_key,
                "max_rows": max_rows,
            },
        )

    @mcp.tool()
    async def onto_playbook_search(
        namespace_slug: str,
        query: str,
        view: str | None = None,
        limit: int = 5,
    ) -> str:
        """Search whole-document scenario Playbooks by intent/symptom (never returns fragmented chunks)."""
        return await _run_with_session(
            "onto_playbook_search",
            {"namespace_slug": namespace_slug, "query": query, "view": view, "limit": limit},
        )

    @mcp.tool()
    async def onto_playbook_show(namespace_slug: str, slug: str) -> str:
        """Read complete, untruncated Playbook Markdown, structured steps, and bound ontology elements."""
        return await _run_with_session(
            "onto_playbook_show",
            {"namespace_slug": namespace_slug, "slug": slug},
        )

    @mcp.tool()
    async def onto_schema_wiki(
        namespace_slug: str, name: str, kind: str = "auto"
    ) -> str:
        """Read complete, untruncated Concept Wiki for an Object, Relation, Operator, Metric, or Action."""
        return await _run_with_session(
            "onto_schema_wiki",
            {"namespace_slug": namespace_slug, "name": name, "kind": kind},
        )

    @mcp.tool()
    async def onto_report_trace(
        namespace_slug: str,
        question: str,
        answer: str = "",
        sql_executed: str | None = None,
        tools_called: list[dict[str, Any]] | None = None,
        retrieved_entities: list[str] | None = None,
        feedback_signal: str = "neutral",
        correction_note: str = "",
        agent_name: str = "mcp-client",
        session_id: str = "",
    ) -> str:
        """Submit an agent trace & correction into onto-pulse's self-learning feedback loop."""
        return await _run_with_session(
            "onto_report_trace",
            {
                "namespace_slug": namespace_slug,
                "question": question,
                "answer": answer,
                "sql_executed": sql_executed,
                "tools_called": tools_called,
                "retrieved_entities": retrieved_entities,
                "feedback_signal": feedback_signal,
                "correction_note": correction_note,
                "agent_name": agent_name,
                "session_id": session_id,
            },
        )

    return mcp


def run_mcp_stdio() -> None:
    """CLI entrypoint for `ontopulse-mcp` stdio transport."""
    server = create_mcp_server()
    server.run(transport="stdio")
