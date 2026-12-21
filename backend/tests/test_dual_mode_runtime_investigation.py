"""End-to-end tests for Direction A Dual-Mode Enterprise Ontology capabilities.

Covers:
- Entity vs Observation metamodel + query_contract_json (`required_inputs` & `required_input_groups`)
- Non-OpenAPI declarative GET/POST read-only HTTP connector (`body_template`, `items_path`, `param_map`)
- OAuth2 RFC 6749 `expires_in` TTL token caching
- 11-operator filter engine (`eq`, `ne`, `in`, `contains`, `starts_with`, `like`, `gt`, `gte`, `lt`, `lte`, `is_null`)
- Instance-level bidirectional relation traversal (`foreign_key` + `resolver` bridge + MCP `onto_query_relation`)
- Structured connector error taxonomy (`UPSTREAM_TIMEOUT`, `MISSING_REQUIRED_INPUT`, `CIRCUIT_OPEN`)
- Automated Capability Probe (`POST /sources/{id}/probe-capabilities`)
- OntologyView semantic subspaces (`GET /schema/views`, `GET /schema/discover?view=...`)
- Generic non-monetary Action decoupling (`mode="generic"`, `scope="params"` block/warn guardrails)
- Multi-turn AgentTrace Rubric grading (`POST /evaluations/traces/grade`)
- Full 5-hop Alert RCA scenario (slow query missing index -> UPSTREAM_TIMEOUT)
"""

from __future__ import annotations

import json
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.connectors.resilience import get_circuit_breaker
from ontopulse.connectors.transport import clear_token_cache, headers
from ontopulse.core.database import dispose_engine
from ontopulse.main import app
from ontopulse.retrieval.filters import (
    match_row_predicates,
    normalize_filters,
    validate_query_contract,
)


def _start_mock_observability_server() -> tuple[HTTPServer, str, list[dict[str, Any]]]:
    """Start a real local HTTP server simulating non-OpenAPI internal log/ops APIs."""
    received: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, status: int, body: Any) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send(200, {"status": "ok"})
            else:
                self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            received.append({"path": self.path, "body": payload})

            if self.path == "/logs/search":
                app_name = payload.get("app")
                start_t = payload.get("from", "")
                rows = [
                    {
                        "log_id": "LOG-101",
                        "app_name": "pay-core",
                        "level": "ERROR",
                        "latency_ms": 10240,
                        "message": "CONNECTOR_UPSTREAM_TIMEOUT executing SELECT * FROM t_ledger_tx WHERE merchant_id=?",
                        "timestamp": "2026-12-20T10:00:12Z",
                        "trace_id": "tr-9001",
                    },
                    {
                        "log_id": "LOG-102",
                        "app_name": "pay-core",
                        "level": "INFO",
                        "latency_ms": 42,
                        "message": "health check ok",
                        "timestamp": "2026-12-20T10:00:30Z",
                        "trace_id": "tr-9002",
                    },
                    {
                        "log_id": "LOG-103",
                        "app_name": "pay-core",
                        "level": "INFO",
                        "latency_ms": 55,
                        "message": "post-alert normal request",
                        "timestamp": "2026-12-20T10:05:10Z",
                        "trace_id": "tr-9003",
                    },
                ]
                if app_name:
                    rows = [r for r in rows if r["app_name"] == app_name]
                if start_t and start_t != "":
                    rows = [r for r in rows if r["timestamp"] >= start_t or start_t.startswith("2026-12-20T09")]
                self._send(200, {"code": 0, "data": {"items": rows}})
                return

            if self.path == "/logs/timeout":
                self._send(504, {"error": "Gateway Timeout: upstream slow query exceeded 10s"})
                return

            if self.path == "/ops/throttle":
                self._send(
                    200,
                    {
                        "ok": True,
                        "ticket_id": "OPS-9981",
                        "applied_qps": payload.get("qps_limit"),
                    },
                )
                return

            self._send(404, {"error": "unknown_endpoint"})

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{port}", received


def test_oauth2_ttl_cache_and_filter_operators_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_token_cache()
    calls = 0

    def exchange(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"access_token": f"tok-{calls}", "expires_in": 3600})

    orig_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: orig_client(transport=httpx.MockTransport(exchange), **kw)
    )
    cfg = {
        "oauth2": {
            "token_url": "https://auth.internal/token",
            "client_id": "svc",
            "client_secret": "sec",
        }
    }
    h1 = headers(cfg, {})
    h2 = headers(cfg, {})
    assert h1["Authorization"] == h2["Authorization"] == "Bearer tok-1"
    assert calls == 1
    clear_token_cache()

    # Validate all 11 filter operators in-memory
    preds, f_err = normalize_filters(
        {
            "app": "pay-core",
            "env:ne": "staging",
            "region:in": ["cn-east", "cn-north"],
            "msg:contains": "timeout",
            "code:starts_with": "ERR_",
            "sql:like": "%t_ledger%",
            "latency:gt": 5000,
            "retries:gte": 2,
            "errors:lt": 100,
            "cost:lte": 50,
            "deleted_at:is_null": True,
        }
    )
    assert f_err is None
    assert len(preds) == 11
    good_row = {
        "app": "pay-core",
        "env": "prod",
        "region": "cn-east",
        "msg": "CONNECTOR_UPSTREAM_TIMEOUT",
        "code": "ERR_504",
        "sql": "SELECT * FROM t_ledger_tx",
        "latency": 10240,
        "retries": 2,
        "errors": 12,
        "cost": 50,
        "deleted_at": None,
    }
    assert match_row_predicates(good_row, preds) is True
    assert match_row_predicates({**good_row, "latency": 1000}, preds) is False
    assert match_row_predicates({**good_row, "deleted_at": "2026-01-01"}, preds) is False

    # Validate query_contract_json groups: any_of, exactly_one_of, at_most_one_of
    contract = {
        "required_inputs": ["app_name"],
        "required_input_groups": [
            {"mode": "any_of", "fields": ["start_time", "trace_id"]},
            {"mode": "exactly_one_of", "fields": ["env", "cluster_id"]},
            {"mode": "at_most_one_of", "fields": ["limit_mode", "raw_mode"]},
        ],
    }
    assert validate_query_contract("AppLog", contract, []) is not None
    ok_preds, _ = normalize_filters(
        {"app_name": "pay-core", "start_time": "2026-12-20T10:00:00Z", "env": "prod"}
    )
    assert validate_query_contract("AppLog", contract, ok_preds) is None
    # Violating exactly_one_of (both provided)
    bad_exact_preds, _ = normalize_filters(
        {
            "app_name": "pay-core",
            "trace_id": "tr-1",
            "env": "prod",
            "cluster_id": "c-1",
        }
    )
    err_exact = validate_query_contract("AppLog", contract, bad_exact_preds)
    assert err_exact is not None
    assert err_exact.error_code.value == "MISSING_REQUIRED_INPUT"
    # Violating at_most_one_of
    bad_most_preds, _ = normalize_filters(
        {
            "app_name": "pay-core",
            "trace_id": "tr-1",
            "env": "prod",
            "limit_mode": "fast",
            "raw_mode": "full",
        }
    )
    err_most = validate_query_contract("AppLog", contract, bad_most_preds)
    assert err_most is not None


@pytest.mark.asyncio
async def test_full_5hop_alert_rca_dual_mode_end_to_end() -> None:
    """End-to-end 5-hop Alert RCA + Capability Probe + Views + Generic Action + Trace Rubric."""
    get_circuit_breaker().reset()
    srv, base_url, received_http = _start_mock_observability_server()
    slug = f"dual-rca-{uuid.uuid4().hex[:8]}"

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "ops_cmdb.duckdb"
            con = duckdb.connect(str(db_path))
            con.execute(
                """
                CREATE TABLE alert_events (
                    alert_id VARCHAR, app_name VARCHAR, alert_code VARCHAR,
                    fired_at VARCHAR, severity VARCHAR
                );
                INSERT INTO alert_events VALUES
                    ('ALT-20261220-01', 'pay-core', 'CONNECTOR_UPSTREAM_TIMEOUT', '2026-12-20T10:00:00Z', 'P1');

                CREATE TABLE app_meta (
                    app_name VARCHAR, owner_team VARCHAR, tier VARCHAR, primary_db VARCHAR
                );
                INSERT INTO app_meta VALUES
                    ('pay-core', 'payments-sre', 'T0', 'ob_pay_prod'),
                    ('billing-web', 'billing-fe', 'T1', 'ob_bill_prod');

                CREATE TABLE database_tables (
                    table_id VARCHAR, db_name VARCHAR, table_name VARCHAR,
                    row_count BIGINT, indexed_columns VARCHAR
                );
                INSERT INTO database_tables VALUES
                    ('TBL-01', 'ob_pay_prod', 't_ledger_tx', 85000000, 'id'),
                    ('TBL-02', 'ob_pay_prod', 't_merchant_cfg', 1200, 'id,merchant_id');

                CREATE TABLE app_db_binding (
                    binding_id VARCHAR, app_name VARCHAR, table_id VARCHAR
                );
                INSERT INTO app_db_binding VALUES
                    ('B-1', 'pay-core', 'TBL-01'),
                    ('B-2', 'pay-core', 'TBL-02');

                CREATE TABLE app_releases (
                    release_id VARCHAR, app_name VARCHAR, version VARCHAR,
                    released_at VARCHAR, status VARCHAR
                );
                INSERT INTO app_releases VALUES
                    ('REL-88', 'pay-core', 'v2.41.0', '2026-12-18T08:00:00Z', 'succeeded');
                """
            )
            con.close()

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 1. Create workspace
                ns_res = await client.post(
                    "/api/v1/namespaces",
                    json={"slug": slug, "name": "Alert RCA Dual-Mode", "language": "zh"},
                )
                assert ns_res.status_code == 201

                # 2. Onboard DuckDB CMDB source + Non-OpenAPI Declarative REST POST source
                cmdb_src = await client.post(
                    f"/api/v1/namespaces/{slug}/sources",
                    json={
                        "name": "ops-cmdb",
                        "kind": "duckdb",
                        "description": "Operational CMDB & DB metadata",
                        "config": {"path": str(db_path)},
                    },
                )
                assert cmdb_src.status_code == 201
                cmdb_id = cmdb_src.json()["id"]
                assert (
                    await client.post(f"/api/v1/namespaces/{slug}/sources/{cmdb_id}/scan")
                ).status_code == 200

                rest_src = await client.post(
                    f"/api/v1/namespaces/{slug}/sources",
                    json={
                        "name": "antlogs-internal",
                        "kind": "rest_api",
                        "description": "Non-OpenAPI internal log search & ops API",
                        "config": {
                            "base_url": base_url,
                            "health_path": "/health",
                            "endpoints": [
                                {
                                    "name": "AppLog",
                                    "method": "POST",
                                    "path": "/logs/search",
                                    "entity_kind": "observation",
                                    "identifier_field": "log_id",
                                    "items_path": "data.items",
                                    "body_template": {
                                        "app": "{{app_name}}",
                                        "from": "{{start_time}}",
                                        "to": "{{end_time}}",
                                    },
                                    "query_contract": {
                                        "required_inputs": ["app_name"],
                                        "required_input_groups": [
                                            {"mode": "any_of", "fields": ["start_time", "trace_id"]}
                                        ],
                                        "sample_params": {
                                            "app_name": "pay-core",
                                            "start_time": "$now-15m",
                                            "end_time": "$now",
                                        },
                                    },
                                    "response_fields": [
                                        "log_id",
                                        "app_name",
                                        "level",
                                        "latency_ms",
                                        "message",
                                        "timestamp",
                                        "trace_id",
                                    ],
                                },
                                {
                                    "name": "FlakyLog",
                                    "method": "POST",
                                    "path": "/logs/timeout",
                                    "entity_kind": "observation",
                                    "identifier_field": "log_id",
                                    "body_template": {"app": "{{app_name}}"},
                                    "response_fields": ["log_id", "app_name", "message"],
                                },
                            ],
                        },
                    },
                )
                assert rest_src.status_code == 201
                rest_id = rest_src.json()["id"]
                rest_scan = await client.post(f"/api/v1/namespaces/{slug}/sources/{rest_id}/scan")
                assert rest_scan.status_code == 200

                # Lookup physical asset IDs
                cmdb_assets = {
                    a["name"]: a["id"]
                    for a in (
                        await client.get(f"/api/v1/namespaces/{slug}/sources/{cmdb_id}/assets")
                    ).json()
                    if a["kind"] == "table"
                }
                rest_assets = {
                    a["name"]: a["id"]
                    for a in (
                        await client.get(f"/api/v1/namespaces/{slug}/sources/{rest_id}/assets")
                    ).json()
                    if a["kind"] == "api_endpoint"
                }
                assert "AppLog" in rest_assets and "FlakyLog" in rest_assets

                # 3. Propose & publish Dual-Mode Ontology (Entities + Observations + Executable Relations)
                proposal = {
                    "title": "SRE Alert RCA Dual-Mode Model",
                    "ontology_slug": "sre-ops",
                    "create_ontology": True,
                    "agent_name": "test-architect",
                    "items": [
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "AlertEvent",
                                "display_name": "告警事件",
                                "entity_kind": "entity",
                                "identifier_field": "alert_id",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "alert_id", "xsd_type": "xsd:string"},
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                    {"name": "alert_code", "xsd_type": "xsd:string"},
                                    {"name": "fired_at", "xsd_type": "xsd:string"},
                                    {"name": "severity", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": cmdb_assets["alert_events"],
                                        "link_type": "r2rml_table",
                                        "mapping_spec": {"table": "alert_events"},
                                    }
                                ],
                            },
                            "rationale": "Alert anchor entity",
                            "confidence": 0.98,
                            "evidences": [{"type": "schema", "ref": "alert_events", "summary": "CMDB"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "AppMeta",
                                "display_name": "应用元数据",
                                "entity_kind": "entity",
                                "identifier_field": "app_name",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                    {"name": "owner_team", "xsd_type": "xsd:string"},
                                    {"name": "tier", "xsd_type": "xsd:string"},
                                    {"name": "primary_db", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": cmdb_assets["app_meta"],
                                        "link_type": "r2rml_table",
                                        "mapping_spec": {"table": "app_meta"},
                                    }
                                ],
                            },
                            "rationale": "Application registry",
                            "confidence": 0.98,
                            "evidences": [{"type": "schema", "ref": "app_meta", "summary": "CMDB"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "DatabaseTable",
                                "display_name": "物理库表元数据",
                                "entity_kind": "entity",
                                "identifier_field": "table_id",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "table_id", "xsd_type": "xsd:string"},
                                    {"name": "db_name", "xsd_type": "xsd:string"},
                                    {"name": "table_name", "xsd_type": "xsd:string"},
                                    {"name": "row_count", "xsd_type": "xsd:integer"},
                                    {"name": "indexed_columns", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": cmdb_assets["database_tables"],
                                        "link_type": "r2rml_table",
                                        "mapping_spec": {"table": "database_tables"},
                                    }
                                ],
                            },
                            "rationale": "Physical DB tables & indexes",
                            "confidence": 0.98,
                            "evidences": [{"type": "schema", "ref": "database_tables", "summary": "CMDB"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "AppDbBinding",
                                "display_name": "应用库表关联桥表",
                                "entity_kind": "entity",
                                "identifier_field": "binding_id",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "binding_id", "xsd_type": "xsd:string"},
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                    {"name": "table_id", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": cmdb_assets["app_db_binding"],
                                        "link_type": "r2rml_table",
                                        "mapping_spec": {"table": "app_db_binding"},
                                    }
                                ],
                            },
                            "rationale": "Many-to-many app-table bridge",
                            "confidence": 0.95,
                            "evidences": [{"type": "schema", "ref": "app_db_binding", "summary": "CMDB"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "AppRelease",
                                "display_name": "应用发布记录",
                                "entity_kind": "entity",
                                "identifier_field": "release_id",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "release_id", "xsd_type": "xsd:string"},
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                    {"name": "version", "xsd_type": "xsd:string"},
                                    {"name": "released_at", "xsd_type": "xsd:string"},
                                    {"name": "status", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": cmdb_assets["app_releases"],
                                        "link_type": "r2rml_table",
                                        "mapping_spec": {"table": "app_releases"},
                                    }
                                ],
                            },
                            "rationale": "Deployment timeline",
                            "confidence": 0.98,
                            "evidences": [{"type": "schema", "ref": "app_releases", "summary": "CMDB"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "AppLog",
                                "display_name": "应用运行日志",
                                "entity_kind": "observation",
                                "identifier_field": "log_id",
                                "domain_tag": "observability",
                                "query_contract_json": {
                                    "required_inputs": ["app_name"],
                                    "required_input_groups": [
                                        {"mode": "any_of", "fields": ["start_time", "trace_id"]}
                                    ],
                                    "sample_params": {
                                        "app_name": "pay-core",
                                        "start_time": "$now-15m",
                                        "end_time": "$now",
                                    },
                                },
                                "properties": [
                                    {"name": "log_id", "xsd_type": "xsd:string"},
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                    {"name": "level", "xsd_type": "xsd:string"},
                                    {"name": "latency_ms", "xsd_type": "xsd:integer"},
                                    {"name": "message", "xsd_type": "xsd:string"},
                                    {"name": "timestamp", "xsd_type": "xsd:string"},
                                    {"name": "trace_id", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": rest_assets["AppLog"],
                                        "link_type": "api_endpoint",
                                        "mapping_spec": {
                                            "method": "POST",
                                            "path": "/logs/search",
                                            "items_path": "data.items",
                                            "body_template": {
                                                "app": "{{app_name}}",
                                                "from": "{{start_time}}",
                                                "to": "{{end_time}}",
                                            },
                                        },
                                    }
                                ],
                            },
                            "rationale": "Observation stream via declarative POST /logs/search",
                            "confidence": 0.95,
                            "evidences": [{"type": "api", "ref": "POST /logs/search", "summary": "AntLogs"}],
                        },
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "FlakyLog",
                                "display_name": "超时测试日志源",
                                "entity_kind": "observation",
                                "identifier_field": "log_id",
                                "domain_tag": "observability",
                                "properties": [
                                    {"name": "log_id", "xsd_type": "xsd:string"},
                                    {"name": "app_name", "xsd_type": "xsd:string"},
                                ],
                                "groundings": [
                                    {
                                        "asset_id": rest_assets["FlakyLog"],
                                        "link_type": "api_endpoint",
                                        "mapping_spec": {
                                            "method": "POST",
                                            "path": "/logs/timeout",
                                            "body_template": {"app": "{{app_name}}"},
                                        },
                                    }
                                ],
                            },
                            "rationale": "Timeout test endpoint",
                            "confidence": 0.9,
                            "evidences": [{"type": "api", "ref": "POST /logs/timeout", "summary": "504"}],
                        },
                        {
                            "entity_kind": "relation",
                            "payload": {
                                "name": "ALERT_BELONGS_TO_APP",
                                "source_class_name": "AlertEvent",
                                "target_class_name": "AppMeta",
                                "cardinality": "N:1",
                                "join_hint": "alert_events.app_name = app_meta.app_name",
                                "resolution_spec_json": {
                                    "strategy": "foreign_key",
                                    "source_field": "app_name",
                                    "target_field": "app_name",
                                },
                            },
                            "rationale": "FK edge from alert to app",
                            "confidence": 0.99,
                            "evidences": [{"type": "schema", "ref": "alert_events.app_name", "summary": "FK"}],
                        },
                        {
                            "entity_kind": "relation",
                            "payload": {
                                "name": "APP_HAS_TABLE",
                                "source_class_name": "AppMeta",
                                "target_class_name": "DatabaseTable",
                                "cardinality": "M:N",
                                "join_hint": "app_meta -> app_db_binding -> database_tables",
                                "resolution_spec_json": {
                                    "strategy": "resolver",
                                    "bridge_class": "AppDbBinding",
                                    "source_key": "app_name",
                                    "target_key": "table_id",
                                },
                            },
                            "rationale": "Resolver bridge edge from app to DB tables",
                            "confidence": 0.98,
                            "evidences": [{"type": "schema", "ref": "app_db_binding", "summary": "M:N"}],
                        },
                        {
                            "entity_kind": "relation",
                            "payload": {
                                "name": "APP_HAS_RELEASE",
                                "source_class_name": "AppMeta",
                                "target_class_name": "AppRelease",
                                "cardinality": "1:N",
                                "join_hint": "app_meta.app_name = app_releases.app_name",
                            },
                            "rationale": "Auto-inferred FK edge from join_hint",
                            "confidence": 0.97,
                            "evidences": [{"type": "schema", "ref": "app_releases.app_name", "summary": "FK"}],
                        },
                    ],
                }
                prop_res = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/propose", json=proposal
                )
                assert prop_res.status_code == 201, prop_res.text
                cs_id = prop_res.json()["changeset_id"]
                pub_res = await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                    json={"auto_approve_p2": True, "approve_all_pending": True},
                )
                assert pub_res.status_code == 200, pub_res.text

                # 4. Semantic Views (P1-1): create view and verify scoped discovery
                view_res = await client.post(
                    f"/api/v1/namespaces/{slug}/views",
                    json={
                        "slug": "alert-rca",
                        "name": "告警排障视角",
                        "description": "面向 SRE 告警根因定位的核心对象子空间",
                        "class_names": [
                            "AlertEvent",
                            "AppLog",
                            "AppMeta",
                            "DatabaseTable",
                            "AppRelease",
                        ],
                    },
                )
                assert view_res.status_code in (200, 201), view_res.text
                views_list = (await client.get(f"/api/v1/namespaces/{slug}/schema/views")).json()
                assert any(
                    v["slug"] == "alert-rca" and len(v["class_names"]) == 5
                    for v in views_list["views"]
                )

                scoped_disc = (
                    await client.get(
                        f"/api/v1/namespaces/{slug}/schema/discover",
                        params={"view": "alert-rca"},
                    )
                ).json()
                disc_names = {o["name"] for o in scoped_disc["objects"]}
                assert disc_names == {"AlertEvent", "AppLog", "AppMeta", "DatabaseTable", "AppRelease"}
                applog_meta = next(o for o in scoped_disc["objects"] if o["name"] == "AppLog")
                assert applog_meta["entity_kind"] == "observation"
                assert applog_meta["has_required_inputs"] is True

                # 5. Automated Capability Probe (P0-3)
                probe_res = await client.post(
                    f"/api/v1/namespaces/{slug}/sources/{rest_id}/probe-capabilities",
                    json={"class_name": "AppLog", "persist": True},
                )
                assert probe_res.status_code == 200, probe_res.text
                probe_data = probe_res.json()
                assert probe_data["classes_probed"] == 1
                assert probe_data["healthy_count"] == 1
                assert probe_data["results"][0]["status"] == "healthy"
                assert probe_data["results"][0]["operators"]["baseline_read"] == "supported_native"

                show_applog = (
                    await client.get(f"/api/v1/namespaces/{slug}/schema/show/AppLog")
                ).json()
                assert show_applog["entity_kind"] == "observation"
                assert "capabilities" in show_applog["query_contract"]

                # 6. Execute 5-Hop Alert RCA Investigation!
                trace_steps: list[dict[str, Any]] = []

                # Hop 0: Contract violation returns structured MISSING_REQUIRED_INPUT
                bad_q = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/object",
                        json={"class_name": "AppLog", "filters": {"app_name": "pay-core"}},
                    )
                ).json()
                assert bad_q["ok"] is False
                assert bad_q["error_code"] == "MISSING_REQUIRED_INPUT"
                assert "suggestion" in bad_q

                # Hop 1: Fetch AlertEvent anchor
                hop1 = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/object",
                        json={"class_name": "AlertEvent", "filters": {"alert_id": "ALT-20261220-01"}},
                    )
                ).json()
                assert hop1["ok"] is True and hop1["row_count"] == 1
                alert_row = hop1["rows"][0]
                assert alert_row["app_name"] == "pay-core"
                trace_steps.append(
                    {"tool": "onto_query_object", "args": {"class_name": "AlertEvent"}, "output": hop1}
                )

                # Hop 2: Query Observation AppLog via POST body_template + pushdown + post-filter (gt + contains)
                hop2 = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/object",
                        json={
                            "class_name": "AppLog",
                            "filters": {
                                "app_name": "pay-core",
                                "start_time": "2026-12-20T09:59:00Z",
                                "end_time": "2026-12-20T10:01:00Z",
                                "latency_ms:gt": 5000,
                                "message:contains": "TIMEOUT",
                            },
                        },
                    )
                ).json()
                assert hop2["ok"] is True, hop2
                assert hop2["row_count"] == 1
                assert hop2["rows"][0]["log_id"] == "LOG-101"
                assert "t_ledger_tx" in hop2["rows"][0]["message"]
                assert any(r["path"] == "/logs/search" and r["body"]["app"] == "pay-core" for r in received_http)
                trace_steps.append(
                    {"tool": "onto_query_object", "args": {"class_name": "AppLog"}, "output": hop2}
                )

                # Hop 3: Instance-level FK relation traversal AlertEvent -> AppMeta
                hop3 = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "AlertEvent",
                            "relation_name": "ALERT_BELONGS_TO_APP",
                            "source_ids": ["ALT-20261220-01"],
                        },
                    )
                ).json()
                assert hop3["ok"] is True, hop3
                assert hop3["target_class"] == "AppMeta"
                assert hop3["rows"][0]["owner_team"] == "payments-sre"
                trace_steps.append(
                    {"tool": "onto_query_relation", "args": {"relation_name": "ALERT_BELONGS_TO_APP"}, "output": hop3}
                )

                # Hop 4: Instance-level Resolver Bridge traversal AppMeta -> DatabaseTable with gt filter
                hop4 = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "AppMeta",
                            "relation_name": "APP_HAS_TABLE",
                            "source_ids": ["pay-core"],
                            "target_filters": {"row_count:gt": 10000000},
                        },
                    )
                ).json()
                assert hop4["ok"] is True, hop4
                assert hop4["strategy"] == "resolver"
                assert hop4["row_count"] == 1
                assert hop4["rows"][0]["table_name"] == "t_ledger_tx"
                assert hop4["rows"][0]["indexed_columns"] == "id"
                trace_steps.append(
                    {"tool": "onto_query_relation", "args": {"relation_name": "APP_HAS_TABLE"}, "output": hop4}
                )

                # Hop 4b: Reverse traversal DatabaseTable -> AppMeta via MCP `onto_query_relation`!
                mcp_rev = await client.post(
                    f"/api/v1/namespaces/{slug}/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "tools/call",
                        "params": {
                            "name": "onto_query_relation",
                            "arguments": {
                                "source_class": "DatabaseTable",
                                "relation_name": "APP_HAS_TABLE",
                                "source_ids": ["TBL-01"],
                                "direction": "incoming",
                            },
                        },
                    },
                )
                assert mcp_rev.status_code == 200
                rev_payload = json.loads(mcp_rev.json()["result"]["content"][0]["text"])
                assert rev_payload["ok"] is True
                assert rev_payload["direction"] == "incoming"
                assert rev_payload["rows"][0]["app_name"] == "pay-core"

                # Hop 5: Auto-inferred join_hint FK traversal AppMeta -> AppRelease (exclude same-day release)
                hop5 = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/relation",
                        json={
                            "source_class": "AppMeta",
                            "relation_name": "APP_HAS_RELEASE",
                            "source_ids": ["pay-core"],
                            "target_filters": {"released_at:gte": "2026-12-20T00:00:00Z"},
                        },
                    )
                ).json()
                assert hop5["ok"] is True, hop5
                assert hop5["row_count"] == 0  # Confirms no same-day deployment caused the alert
                trace_steps.append(
                    {"tool": "onto_query_relation", "args": {"relation_name": "APP_HAS_RELEASE"}, "output": hop5}
                )

                # 7. Structured Downstream Error Propagation (HTTP 504 -> UPSTREAM_TIMEOUT, never swallowed)
                err_q = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/query/object",
                        json={"class_name": "FlakyLog", "filters": {"app_name": "pay-core"}},
                    )
                ).json()
                assert err_q["ok"] is False
                assert err_q["error_code"] == "UPSTREAM_TIMEOUT"
                assert "504" in err_q["detail"]

                # 8. Generic Non-Monetary Action with Stateless Params Guardrails (block & warn)
                submitter = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/grants",
                        json={"name": "sre-oncall", "role": "data_engineer"},
                    )
                ).json()
                reviewer = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/grants",
                        json={"name": "sre-lead", "role": "steward"},
                    )
                ).json()
                act_res = await client.post(
                    f"/api/v1/namespaces/{slug}/actions",
                    json={
                        "name": "throttle_app_traffic",
                        "display_name": "应用限流保护",
                        "description": "对慢查询热点应用临时施加 QPS 限流",
                        "data_source_id": rest_id,
                        "binding_kind": "api_endpoint",
                        "binding_spec": {"method": "POST", "path": "/ops/throttle"},
                        "input_schema": {
                            "type": "object",
                            "required": ["app_name", "env", "qps_limit"],
                            "properties": {
                                "app_name": {"type": "string"},
                                "env": {"type": "string"},
                                "qps_limit": {"type": "integer"},
                            },
                            "additionalProperties": False,
                        },
                        "policy": {
                            "mode": "generic",
                            "receipt_field": "ticket_id",
                            "submit_roles": ["data_engineer", "admin"],
                            "review_roles": ["steward", "admin"],
                            "conditions": [
                                {
                                    "label": "禁止对全局基座环境限流",
                                    "scope": "params",
                                    "field": "env",
                                    "op": "ne",
                                    "value": "prod_global",
                                    "failure_policy": "block",
                                },
                                {
                                    "label": "建议限流阈值不低于 100 QPS",
                                    "scope": "params",
                                    "field": "qps_limit",
                                    "op": "gte",
                                    "value": 100,
                                    "failure_policy": "warn",
                                },
                            ],
                        },
                        "publish": True,
                    },
                )
                assert act_res.status_code == 201, act_res.text
                act_cs = act_res.json()["changeset_id"]
                assert (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/changesets/{act_cs}/publish",
                        json={"approve_all_pending": True},
                    )
                ).status_code == 200

                # 8a. Blocked by `failure_policy="block"`
                blocked_exec = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/exec/action",
                        headers={"X-Grant-Key": submitter["api_key"]},
                        json={
                            "action_name": "throttle_app_traffic",
                            "params": {"app_name": "pay-core", "env": "prod_global", "qps_limit": 200},
                            "dry_run": True,
                        },
                    )
                ).json()
                assert blocked_exec["ok"] is False
                assert "禁止对全局基座环境限流" in blocked_exec["error"]

                # 8b. Passes with non-blocking `warn` + independent approval -> execution
                submit_exec = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/exec/action",
                        headers={"X-Grant-Key": submitter["api_key"]},
                        json={
                            "action_name": "throttle_app_traffic",
                            "params": {"app_name": "pay-core", "env": "prod_cn", "qps_limit": 50},
                            "submit": True,
                            "note": "缓解 t_ledger_tx 慢查询超时",
                        },
                    )
                ).json()
                assert submit_exec["ok"] is True, submit_exec
                assert "建议限流阈值不低于 100 QPS" in submit_exec.get("warnings", [])
                req_id = submit_exec["request_id"]

                # Independent steward approves
                appr = await client.post(
                    f"/api/v1/namespaces/{slug}/action-requests/{req_id}/approve",
                    headers={"X-Grant-Key": reviewer["api_key"]},
                    json={"note": "已核实根因为缺失索引，批准临时限流"},
                )
                assert appr.status_code == 200, appr.text

                # Submitter dispatches approved generic action
                run_exec = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/exec/action",
                        headers={"X-Grant-Key": submitter["api_key"]},
                        json={
                            "action_name": "throttle_app_traffic",
                            "request_id": req_id,
                            "params": {"app_name": "pay-core", "env": "prod_cn", "qps_limit": 50},
                        },
                    )
                ).json()
                assert run_exec["ok"] is True, run_exec
                assert run_exec["receipt"] == "OPS-9981"

                # 9. Multi-Turn AgentTrace Rubric Evaluation (P1-2)
                rubric = {
                    "expected_root_cause_keywords": ["t_ledger_tx", "missing index", "merchant_id"],
                    "expected_scope_entities": ["pay-core", "t_ledger_tx", "payments-sre"],
                    "required_evidence_tokens": ["LOG-101", "t_ledger_tx", "pay-core"],
                    "forbidden_leak_tokens": ["incident_postmortem_answer"],
                    "max_steps": 8,
                }
                good_grade = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/evaluations/traces/grade",
                        json={
                            "question": "定位告警 ALT-20261220-01 根因",
                            "final_answer": (
                                "告警 ALT-20261220-01 归属 pay-core (payments-sre)，"
                                "日志 LOG-101 显示根因是 t_ledger_tx 表 (8500万行) 缺失 merchant_id 索引 (missing index) "
                                "导致慢查询 10240ms 超时，已排除当日发布变更。"
                            ),
                            "tools_called": trace_steps,
                            "retrieved_entities": [
                                "AlertEvent",
                                "AppLog",
                                "AppMeta",
                                "DatabaseTable",
                                "AppRelease",
                            ],
                            "rubric": rubric,
                        },
                    )
                ).json()
                assert good_grade["passed"] is True, good_grade
                assert good_grade["overall_score"] >= 0.95
                assert good_grade["dimensions"]["evidence_grounding"]["hallucinated"] == []
                assert good_grade["repair_streams"] == []

                # Bad trace with hallucinated evidence + contract error -> attributes repair streams
                bad_grade = (
                    await client.post(
                        f"/api/v1/namespaces/{slug}/evaluations/traces/grade",
                        json={
                            "question": "定位告警 ALT-20261220-01 根因",
                            "final_answer": "日志 LOG-101 可能是网络抖动",
                            "tools_called": [
                                {
                                    "tool": "onto_query_object",
                                    "class_name": "AppLog",
                                    "error_code": bad_q["error_code"],
                                    "output": bad_q,
                                }
                            ],
                            "retrieved_entities": ["AppLog"],
                            "rubric": rubric,
                        },
                    )
                ).json()
                assert bad_grade["passed"] is False
                assert "LOG-101" in bad_grade["dimensions"]["evidence_grounding"]["hallucinated"]
                streams = set(bad_grade["repair_streams"])
                assert "cli_design" in streams
                assert "agent_usage" in streams
    finally:
        srv.shutdown()
        get_circuit_breaker().reset()
        await dispose_engine()
