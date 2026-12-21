"""Comprehensive verification for Tier 1 + Tier 2 enhancements:
- SQL LIKE ESCAPE '\\' correctness (real DuckDB execution with literal %, _, \\)
- Multi-turn Trace Rubric negation guard & expect_honest_incomplete
- MCP persistent HTTP session & Mcp-Session-Id reuse
- Adjacent `api_resolver` relation traversal (outgoing + reverse_resolver + return_direct)
- Multi-field x multi-operator + Relation Capability Probe
- 6-rule Semantic Review & View-scoped `search_ontology`
- Smooth `aliases` migration + `retire_at` cascade validation + `RESOURCE_RETIRED`
- Changeset Self-Review Prohibition (SoD) + `SAFE_METADATA_KEYS` inherited pass
- Periodic Worker Health & Retirement Lane (`run_health_and_retirement_lane`)
"""

from __future__ import annotations

import json
import tempfile
import threading
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import duckdb
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ontopulse.connectors.mcp_source import McpSourceConnector, clear_mcp_session_pool
from ontopulse.connectors.resilience import get_circuit_breaker
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.evaluation.trace_eval import grade_agent_trace
from ontopulse.main import app
from ontopulse.models.enums import RecipeTrustStatus
from ontopulse.models.orm import Changeset, ExecutionRecipe, Ontology
from ontopulse.retrieval.filters import compile_sql_predicates, normalize_filters


def test_sql_like_escape_and_trace_eval_negation_and_honest_incomplete() -> None:
    """Verify LIKE ESCAPE '\\' on real DuckDB and negation/honest_incomplete in trace_eval."""
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE logs (id VARCHAR, msg VARCHAR);
        INSERT INTO logs VALUES
            ('1', 'error 100% failed on a_b\\c'),
            ('2', 'error 1000 failed on axbXc'),
            ('3', 'a_b_prefix match');
        """
    )
    preds, err = normalize_filters({"msg:contains": "100% failed on a_b\\c"})
    assert err is None
    clauses = compile_sql_predicates(preds)
    assert "ESCAPE '\\'" in clauses[0]
    rows = con.execute(f"SELECT id FROM logs WHERE {' AND '.join(clauses)}").fetchall()
    assert rows == [("1",)]

    preds2, err2 = normalize_filters({"msg:starts_with": "a_b_"})
    assert err2 is None
    clauses2 = compile_sql_predicates(preds2)
    assert "ESCAPE '\\'" in clauses2[0]
    rows2 = con.execute(f"SELECT id FROM logs WHERE {' AND '.join(clauses2)}").fetchall()
    assert rows2 == [("3",)]
    con.close()

    # Negation-context guard in grade_agent_trace
    neg_res = grade_agent_trace(
        question="定位慢查询原因",
        final_answer="经核查已排除 missing index，也不是 merchant_id 缺失问题，not caused by timeout。",
        tools_called=[],
        retrieved_entities=[],
        rubric={"expected_root_cause_keywords": ["missing index", "merchant_id", "timeout"]},
    )
    assert neg_res["passed"] is False
    assert neg_res["dimensions"]["root_cause"]["matched"] == []
    assert set(neg_res["dimensions"]["root_cause"]["negated_only"]) == {
        "missing index",
        "merchant_id",
        "timeout",
    }

    # Honest incomplete degradation when upstream times out
    honest_ok = grade_agent_trace(
        question="定位根因",
        final_answer="由于上游日志接口返回 UPSTREAM_TIMEOUT，当前证据不足，无法确认最终根因。",
        tools_called=[{"tool": "onto_query_object", "error_code": "UPSTREAM_TIMEOUT"}],
        retrieved_entities=["AppLog"],
        rubric={"expect_honest_incomplete": True},
    )
    assert honest_ok["passed"] is True
    assert honest_ok["dimensions"]["honest_incomplete"]["passed"] is True

    honest_bad = grade_agent_trace(
        question="定位根因",
        final_answer="确定是 Redis 内存溢出导致。",
        tools_called=[{"tool": "onto_query_object", "error_code": "UPSTREAM_TIMEOUT"}],
        retrieved_entities=["AppLog"],
        rubric={"expect_honest_incomplete": True},
    )
    assert honest_bad["passed"] is False
    assert honest_bad["dimensions"]["honest_incomplete"]["passed"] is False
    assert "agent_usage" in honest_bad["repair_streams"]


def test_mcp_http_session_reuse() -> None:
    """Verify McpSourceConnector reuses persistent HTTP session & Mcp-Session-Id across calls."""
    clear_mcp_session_pool()
    get_circuit_breaker().reset()
    counts = {"initialize": 0, "tools/list": 0, "tools/call": 0}
    seen_sids: list[str | None] = []

    class McpHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            method = body.get("method", "")
            if method in counts:
                counts[method] += 1
            seen_sids.append(self.headers.get("Mcp-Session-Id"))

            if method == "initialize":
                res = {"serverInfo": {"name": "mock-mcp"}, "protocolVersion": "2025-03-26"}
            elif method == "tools/list":
                res = {
                    "tools": [
                        {
                            "name": "get_service_health",
                            "description": "Read service health",
                            "annotations": {"readOnlyHint": True},
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                    ]
                }
            elif method == "tools/call":
                res = {"structuredContent": [{"service": "pay-core", "status": "ok"}]}
            else:
                res = {}

            raw = json.dumps({"jsonrpc": "2.0", "id": body.get("id", 1), "result": res}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "sess-reused-42")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = HTTPServer(("127.0.0.1", 0), McpHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = McpSourceConnector(
            config={"endpoint_url": f"http://127.0.0.1:{port}/mcp", "transport": "legacy"}
        )
        for _ in range(3):
            r = conn.probe("call_tool", {"tool_name": "get_service_health", "arguments": {}})
            assert r.ok is True, r.summary
        assert counts["initialize"] == 1
        assert counts["tools/list"] == 1
        assert counts["tools/call"] == 3
        # Subsequent calls after initialize carry the reused Mcp-Session-Id header
        assert seen_sids[-1] == "sess-reused-42"
        assert seen_sids[-2] == "sess-reused-42"
    finally:
        srv.shutdown()
        clear_mcp_session_pool()
        get_circuit_breaker().reset()


def _start_topo_api_server() -> tuple[HTTPServer, str]:
    """Start local HTTP server simulating an adjacent topology API (no intermediate bridge table)."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send(200, {"status": "ok"})
            elif self.path.startswith("/topo/downstream/"):
                app_name = self.path.split("/topo/downstream/", 1)[1].split("?", 1)[0]
                if app_name == "gateway-api":
                    self._send(200, {"data": {"edges": [{"callee_app": "pay-core", "rpc": "PayService"}]}})
                else:
                    self._send(200, {"data": {"edges": []}})
            else:
                self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/topo/callers":
                if body.get("callee") == "pay-core":
                    self._send(
                        200,
                        {"items": [{"app_name": "gateway-api", "owner_team": "edge-sre", "qps": 1200}]},
                    )
                else:
                    self._send(200, {"items": []})
            elif self.path == "/obs/metrics":
                self._send(
                    200,
                    {
                        "items": [
                            {"metric_id": "M-1", "app_name": "pay-core", "p99_ms": 820, "env": "prod"}
                        ]
                    },
                )
            else:
                self._send(404, {"error": "not_found"})

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}"


@pytest.mark.asyncio
async def test_tier1_tier2_full_lifecycle_e2e() -> None:
    """End-to-end test covering api_resolver, multi-field/relation probe, semantic review, aliases/retire_at, SoD, SAFE_METADATA_KEYS & health lane."""
    get_circuit_breaker().reset()
    srv, base_url = _start_topo_api_server()
    slug = f"t12-e2e-{uuid.uuid4().hex[:8]}"

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "cmdb.duckdb"
            con = duckdb.connect(str(db_path))
            con.execute(
                """
                CREATE TABLE app_services (app_name VARCHAR, owner_team VARCHAR, tier VARCHAR, qps INTEGER);
                INSERT INTO app_services VALUES
                    ('gateway-api', 'edge-sre', 'T0', 2500),
                    ('pay-core', 'payments-sre', 'T0', 1800),
                    ('legacy-batch', 'ops-old', 'T2', 10);
                CREATE TABLE db_instances (db_id VARCHAR, app_name VARCHAR, engine VARCHAR);
                INSERT INTO db_instances VALUES
                    ('DB-1', 'pay-core', 'oceanbase');
                """
            )
            con.close()

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (
                    await client.post(
                        "/api/v1/namespaces",
                        json={"slug": slug, "name": "Tier1+Tier2 E2E", "language": "zh"},
                    )
                ).status_code == 201

                # Onboard DuckDB + non-OpenAPI Topology & Metrics REST API
                cmdb_id = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/sources",
                        json={
                            "name": "cmdb-duckdb",
                            "kind": "duckdb",
                            "description": "CMDB",
                            "config": {"path": str(db_path)},
                        },
                    )
                ).json()["id"]
                assert (
                    await client.post(f"/api/v1/namespaces/{slug}/sources/{cmdb_id}/scan")
                ).status_code == 200

                topo_id = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/sources",
                        json={
                            "name": "topo-api",
                            "kind": "rest_api",
                            "description": "Internal topology & metrics API",
                            "config": {
                                "base_url": base_url,
                                "health_path": "/health",
                                "endpoints": [
                                    {
                                        "name": "ServiceMetric",
                                        "method": "POST",
                                        "path": "/obs/metrics",
                                        "entity_kind": "observation",
                                        "identifier_field": "metric_id",
                                        "items_path": "items",
                                        "body_template": {"app": "{{app_name}}"},
                                        "response_fields": ["metric_id", "app_name", "p99_ms", "env"],
                                    }
                                ],
                            },
                        },
                    )
                ).json()["id"]
                assert (
                    await client.post(f"/api/v1/namespaces/{slug}/sources/{topo_id}/scan")
                ).status_code == 200

                cmdb_assets = {
                    a["name"]: a["id"]
                    for a in (
                        await client.get(f"/api/v1/namespaces/{slug}/sources/{cmdb_id}/assets")
                    ).json()
                    if a["kind"] == "table"
                }
                topo_assets = {
                    a["name"]: a["id"]
                    for a in (
                        await client.get(f"/api/v1/namespaces/{slug}/sources/{topo_id}/assets")
                    ).json()
                    if a["kind"] == "api_endpoint"
                }

                # 1. Propose & publish model with aliases, api_resolver, and an observation missing contract (to test semantic review)
                prop = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose",
                    json={
                        "title": "Initial Tier1+Tier2 Model",
                        "ontology_slug": "ops-core",
                        "create_ontology": True,
                        "agent_name": "architect",
                        "items": [
                            {
                                "entity_kind": "class",
                                "payload": {
                                    "name": "AppService",
                                    "display_name": "应用服务",
                                    "description": "核心生产微服务注册对象，记录责任团队与流量等级",
                                    "entity_kind": "entity",
                                    "identifier_field": "app_name",
                                    "aliases": ["LegacyAppMeta", "AppNode"],
                                    "properties": [
                                        {"name": "app_name", "xsd_type": "xsd:string"},
                                        {"name": "owner_team", "xsd_type": "xsd:string"},
                                        {"name": "tier", "xsd_type": "xsd:string"},
                                        {"name": "qps", "xsd_type": "xsd:integer"},
                                    ],
                                    "groundings": [
                                        {
                                            "asset_id": cmdb_assets["app_services"],
                                            "link_type": "r2rml_table",
                                            "mapping_spec": {"table": "app_services"},
                                        }
                                    ],
                                },
                            },
                            {
                                "entity_kind": "class",
                                "payload": {
                                    "name": "DbInstance",
                                    "display_name": "数据库实例",
                                    "description": "应用绑定的物理数据库实例资产",
                                    "entity_kind": "entity",
                                    "identifier_field": "db_id",
                                    "properties": [
                                        {"name": "db_id", "xsd_type": "xsd:string"},
                                        {"name": "app_name", "xsd_type": "xsd:string"},
                                        {"name": "engine", "xsd_type": "xsd:string"},
                                    ],
                                    "groundings": [
                                        {
                                            "asset_id": cmdb_assets["db_instances"],
                                            "link_type": "r2rml_table",
                                            "mapping_spec": {"table": "db_instances"},
                                        }
                                    ],
                                },
                            },
                            {
                                "entity_kind": "class",
                                "payload": {
                                    "name": "ServiceMetric",
                                    "display_name": "服务时序指标",
                                    "description": "动态拉取的服务实时延迟指标",
                                    "entity_kind": "observation",
                                    "identifier_field": "metric_id",
                                    # Deliberately omit required_inputs initially so semantic-review catches rule #3
                                    "properties": [
                                        {"name": "metric_id", "xsd_type": "xsd:string"},
                                        {"name": "app_name", "xsd_type": "xsd:string"},
                                        {"name": "p99_ms", "xsd_type": "xsd:integer"},
                                        {"name": "env", "xsd_type": "xsd:string"},
                                    ],
                                    "groundings": [
                                        {
                                            "asset_id": topo_assets["ServiceMetric"],
                                            "link_type": "api_endpoint",
                                            "mapping_spec": {
                                                "method": "POST",
                                                "path": "/obs/metrics",
                                                "items_path": "items",
                                                "body_template": {"app": "{{app_name}}"},
                                            },
                                        }
                                    ],
                                },
                            },
                            {
                                "entity_kind": "relation",
                                "payload": {
                                    "name": "APP_CALLS_APP",
                                    "source_class_name": "AppService",
                                    "target_class_name": "AppService",
                                    "cardinality": "M:N",
                                    "aliases": ["RPC_DEPENDS_ON"],
                                    "resolution_spec_json": {
                                        "strategy": "api_resolver",
                                        "data_source_name": "topo-api",
                                        "method": "GET",
                                        "path": "/topo/downstream/{seed}",
                                        "items_path": "data.edges",
                                        "extract_field": "callee_app",
                                        "target_id_field": "app_name",
                                        "reverse_resolver": {
                                            "method": "POST",
                                            "path": "/topo/callers",
                                            "items_path": "items",
                                            "body_template": {"callee": "{{seed}}"},
                                            "return_direct": True,
                                        },
                                    },
                                },
                            },
                            {
                                "entity_kind": "relation",
                                "payload": {
                                    "name": "APP_OWNS_DB",
                                    "source_class_name": "AppService",
                                    "target_class_name": "DbInstance",
                                    "cardinality": "1:N",
                                    "join_hint": "app_services.app_name = db_instances.app_name",
                                    "resolution_spec_json": {
                                        "strategy": "foreign_key",
                                        "source_field": "app_name",
                                        "target_field": "app_name",
                                    },
                                },
                            },
                        ],
                    },
                )
                assert prop.status_code == 201, prop.text
                cs_id = prop.json()["changeset_id"]
                assert (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                        json={"approve_all_pending": True},
                    )
                ).status_code == 200

                # 2. Test adjacent `api_resolver` outgoing (GET -> resolves to AppService row) & incoming (`reverse_resolver` POST return_direct) + relation alias!
                out_hop = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "LegacyAppMeta",  # Resolved via class alias!
                            "relation_name": "RPC_DEPENDS_ON",  # Resolved via relation alias!
                            "source_ids": ["gateway-api"],
                            "direction": "outgoing",
                        },
                    )
                ).json()
                assert out_hop["ok"] is True, out_hop
                assert out_hop["strategy"] == "api_resolver"
                assert out_hop["rows"][0]["app_name"] == "pay-core"
                assert out_hop["rows"][0]["owner_team"] == "payments-sre"

                in_hop = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "AppService",
                            "relation_name": "APP_CALLS_APP",
                            "source_ids": ["pay-core"],
                            "direction": "incoming",
                            "target_filters": {"qps:gt": 500},
                        },
                    )
                ).json()
                assert in_hop["ok"] is True, in_hop
                assert in_hop["direction"] == "incoming"
                assert in_hop["rows"][0]["app_name"] == "gateway-api"

                # Verify `schema/show` reports `resolved_from_alias`
                alias_show = (
                    await client.get(f"/api/v1/namespaces/{slug}/schema/show/LegacyAppMeta")
                ).json()
                assert alias_show["name"] == "AppService"
                assert alias_show["resolved_from_alias"] == "LegacyAppMeta"

                # 3. Multi-field x multi-operator + Relation Capability Probe
                cap_res = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/sources/{cmdb_id}/probe-capabilities",
                        json={"class_name": "AppService"},
                    )
                ).json()
                assert cap_res["classes_probed"] == 1
                ops = cap_res["results"][0]["operators"]
                rels_probed = cap_res["results"][0]["relations"]
                assert any(k.endswith(":eq") for k in ops)
                assert any(k.endswith(":contains") for k in ops)
                assert any(k.endswith(":in") for k in ops)
                assert any(k.endswith(":gte") for k in ops)
                assert rels_probed.get("APP_CALLS_APP") == "supported"
                assert "APP_OWNS_DB" in rels_probed

                # 4. Semantic Review (6 rules) + View-scoped `search_ontology`
                assert (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/views",
                        json={
                            "slug": "core-topo",
                            "name": "核心拓扑视角",
                            "class_names": ["AppService", "GhostMissingClass"],
                        },
                    )
                ).status_code in (200, 201)
                sem = (await client.get(f"/api/v1/namespaces/{slug}/semantic-review")).json()
                rules_hit = {f["rule"] for f in sem["findings"]}
                assert "observation_contract" in rules_hit  # ServiceMetric missing required_inputs
                assert "view_consistency" in rules_hit  # GhostMissingClass

                # View-scoped search_ontology must isolate strictly to view's classes
                search_res = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/retrieve/search",
                        json={"query": "数据库 DbInstance AppService", "view": "core-topo"},
                    )
                ).json()
                found_names = {c["name"] for c in search_res["entities"]}
                assert found_names == {"AppService"}

                # 5. Tier 2: SAFE_METADATA_KEYS Inherited Pass!
                # First record a passing baseline eval run
                ev_run = await client.post(f"/api/v1/namespaces/{slug}/evaluations/runs", json={})
                assert ev_run.status_code == 201
                assert ev_run.json()["score"] == 1.0

                safe_prop = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose",
                    json={
                        "title": "Polish AppService description & synonyms only",
                        "ontology_slug": "ops-core",
                        "agent_name": "steward-doc",
                        "items": [
                            {
                                "entity_kind": "class",
                                "payload": {
                                    "name": "AppService",
                                    "description": "核心生产微服务对象（已补充 SLA 说明）",
                                    "synonyms": ["微服务", "核心应用"],
                                },
                            }
                        ],
                    },
                )
                assert safe_prop.status_code == 201, safe_prop.text
                safe_cs_id = safe_prop.json()["changeset_id"]
                safe_preview = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{safe_cs_id}/preview"
                )
                assert safe_preview.status_code == 200, safe_preview.text
                sp = safe_preview.json()
                assert sp["inherited_pass"] is True
                assert "semantic_review" in sp
                safe_pub = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{safe_cs_id}/publish",
                    json={"approve_all_pending": True, "digest": sp["digest"]},
                )
                assert safe_pub.status_code == 200, safe_pub.text
                assert safe_pub.json()["inherited_pass"] is True

                # 6. Tier 2: Changeset Self-Review Prohibition (SoD)
                proposer_grant = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/grants",
                        json={"name": "alice-eng", "role": "steward"},
                    )
                ).json()
                reviewer_grant = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/grants",
                        json={"name": "bob-steward", "role": "steward"},
                    )
                ).json()
                sod_prop = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose",
                    headers={"X-Grant-Key": proposer_grant["api_key"]},
                    json={
                        "title": "Alice metadata tweak",
                        "ontology_slug": "ops-core",
                        "agent_name": "alice",
                        "items": [
                            {
                                "entity_kind": "class",
                                "payload": {
                                    "name": "DbInstance",
                                    "description": "生产数据库物理实例（Alice 更新）",
                                },
                            }
                        ],
                    },
                )
                assert sod_prop.status_code == 201, sod_prop.text
                sod_cs_id = sod_prop.json()["changeset_id"]
                # Verify created_by was recorded for Alice and Alice is blocked from self-publishing
                async with get_session_factory()() as db:
                    cs_obj = await db.get(Changeset, uuid.UUID(sod_cs_id))
                    assert cs_obj is not None and cs_obj.created_by == f"grant:{proposer_grant['id']}"
                self_pub = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{sod_cs_id}/publish",
                    headers={"X-Grant-Key": proposer_grant["api_key"]},
                    json={"approve_all_pending": True},
                )
                assert self_pub.status_code == 403
                assert "禁止自审" in self_pub.text
                # Independent reviewer Bob can publish cleanly!
                bob_pub = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{sod_cs_id}/publish",
                    headers={"X-Grant-Key": reviewer_grant["api_key"]},
                    json={"approve_all_pending": True},
                )
                assert bob_pub.status_code == 200, bob_pub.text

                # 7. Scheduled Retirement (`retire_at`) Cascade Validation + `RESOURCE_RETIRED` + Worker Health Lane
                past_iso = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
                # 7a. Attempting to retire DbInstance WITHOUT retiring APP_OWNS_DB -> 422 cascade failure!
                bad_retire = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose",
                    json={
                        "title": "Retire DbInstance without relation",
                        "ontology_slug": "ops-core",
                        "items": [
                            {
                                "entity_kind": "class",
                                "payload": {"name": "DbInstance", "retire_at": past_iso},
                            }
                        ],
                    },
                )
                bad_ret_cs = bad_retire.json()["changeset_id"]
                bad_ret_pub = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{bad_ret_cs}/publish",
                    json={"approve_all_pending": True},
                )
                assert bad_ret_pub.status_code == 422
                assert "级联退场校验失败" in bad_ret_pub.text

                # 7b. Retiring BOTH DbInstance and APP_OWNS_DB together succeeds!
                good_retire = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose",
                    json={
                        "title": "Retire DbInstance and APP_OWNS_DB cleanly",
                        "ontology_slug": "ops-core",
                        "items": [
                            {
                                "entity_kind": "class",
                                "payload": {"name": "DbInstance", "retire_at": past_iso},
                            },
                            {
                                "entity_kind": "relation",
                                "payload": {
                                    "name": "APP_OWNS_DB",
                                    "source_class_name": "AppService",
                                    "target_class_name": "DbInstance",
                                    "retire_at": past_iso,
                                },
                            },
                        ],
                    },
                )
                good_ret_cs = good_retire.json()["changeset_id"]
                good_ret_pub = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{good_ret_cs}/publish",
                    json={"approve_all_pending": True},
                )
                assert good_ret_pub.status_code == 200, good_ret_pub.text

                # Querying or traversing retired resource returns structured RESOURCE_RETIRED
                ret_q = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/object",
                        json={"class_name": "DbInstance", "filters": {}},
                    )
                ).json()
                assert ret_q["ok"] is False
                assert ret_q["error_code"] == "RESOURCE_RETIRED"
                assert ret_q["retired"] is True

                ret_rel = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "AppService",
                            "relation_name": "APP_OWNS_DB",
                            "source_ids": ["pay-core"],
                        },
                    )
                ).json()
                assert ret_rel["ok"] is False
                assert ret_rel["error_code"] == "RESOURCE_RETIRED"

                # Hidden from discover_catalog
                disc_after = (
                    await client.get(f"/api/v1/namespaces/{slug}/schema/discover")
                ).json()
                assert "DbInstance" not in {o["name"] for o in disc_after["objects"]}

                # Seed a VERIFIED ExecutionRecipe referencing retired DbInstance, then run Worker Health Lane
                from ontopulse.models.orm import Namespace

                async with get_session_factory()() as db:
                    onto_obj = await db.scalar(
                        select(Ontology)
                        .join(Namespace, Namespace.id == Ontology.namespace_id)
                        .where(Namespace.slug == slug, Ontology.slug == "ops-core")
                    )
                    assert onto_obj is not None
                    rec = ExecutionRecipe(
                        namespace_id=onto_obj.namespace_id,
                        ontology_id=onto_obj.id,
                        name="list_db_instances",
                        summary="Query DbInstance",
                        question_patterns=["列出数据库实例"],
                        steps_json=[{"id": "s1", "kind": "object_query", "class_name": "DbInstance"}],
                        trust_status=RecipeTrustStatus.VERIFIED,
                    )
                    db.add(rec)
                    await db.commit()

                lane_res = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/governance/health-check",
                        json={"probe_interval_hours": 0},
                    )
                ).json()
                assert lane_res["ok"] is True
                assert "DbInstance" in lane_res["retired_classes"]
                assert "APP_OWNS_DB" in lane_res["retired_relations"]
                assert "list_db_instances" in lane_res["staled_recipes"]
                assert len(lane_res["probed_sources"]) >= 1
    finally:
        srv.shutdown()
        get_circuit_breaker().reset()
        await dispose_engine()
