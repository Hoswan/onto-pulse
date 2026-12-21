"""End-to-end tests for the unified Object + Relation + Read-Only Query Operator + Write Action model,
symmetrical CLI/MCP commands, capability probing, semantic review, and hash-based skill auto-sync.
"""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import duckdb
import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.cli import main as cli_main
from ontopulse.cli import skills as cli_skills
from ontopulse.core.database import dispose_engine
from ontopulse.main import app


def _start_log_operator_server() -> tuple[HTTPServer, int]:
    """Spin up a tiny local HTTP server implementing POST /logs/search (with 504 timeout simulation)."""

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
            if self.path.startswith("/logs/search"):
                app_name = body.get("app_name")
                if app_name == "timeout-app":
                    self.send_response(504)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": "upstream gateway timeout"}).encode("utf-8"))
                    return
                items = [
                    {
                        "log_id": "lg-1",
                        "app_name": "order-svc",
                        "timestamp": "2026-12-21T10:00:30Z",
                        "latency_ms": 10012,
                        "message": "CONNECTOR_UPSTREAM_TIMEOUT on t_settlement_ledger",
                    },
                    {
                        "log_id": "lg-2",
                        "app_name": "order-svc",
                        "timestamp": "2026-12-21T10:01:00Z",
                        "latency_ms": 25,
                        "message": "OK normal query",
                    },
                ]
                if app_name:
                    items = [x for x in items if x["app_name"] == app_name]
                kw = body.get("keyword")
                if kw:
                    items = [x for x in items if str(kw).lower() in x["message"].lower()]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"items": items}).encode("utf-8"))
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_unified_cli_level2_level3_commands_and_compat(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify explicit query object/relation/operator/metric, schema operator/action, exec plan/run/status/reconcile, and shorthand compat."""
    calls: list[tuple[str, str, dict[str, Any] | None, dict[str, Any] | None]] = []

    def _fake_api_request(
        prof: Any,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        calls.append((method, path, params, json_body))
        return {"ok": True, "found": True, "rows": [], "row_count": 0}

    monkeypatch.setattr(cli_main, "api_request", _fake_api_request)
    base = ["--server-url", "http://mock", "--workspace", "ws1"]

    # 1. schema operator & schema action
    assert cli_main.main([*base, "schema", "operator", "ServiceApp.search_logs"]) == 0
    assert calls[-1][0:2] == ("GET", "/namespaces/ws1/schema/operator/ServiceApp.search_logs")

    assert cli_main.main([*base, "schema", "action", "limit_app_traffic"]) == 0
    assert calls[-1][0:2] == ("GET", "/namespaces/ws1/schema/action/limit_app_traffic")

    # 2. query object (explicit) & shorthand compat `query AlertEvent --id ...`
    assert cli_main.main([*base, "query", "object", "AlertEvent", "--id", "AL-1"]) == 0
    assert calls[-1][1] == "/namespaces/ws1/query/object"
    assert calls[-1][3] and calls[-1][3]["class_name"] == "AlertEvent"
    assert calls[-1][3]["filters"] == {"id": "AL-1"}

    assert cli_main.main([*base, "query", "AlertEvent", "--id", "AL-2"]) == 0
    assert calls[-1][1] == "/namespaces/ws1/query/object"
    assert calls[-1][3] and calls[-1][3]["filters"] == {"id": "AL-2"}

    # 3. query relation
    assert (
        cli_main.main(
            [*base, "query", "relation", "AlertEvent", "ALERT_APP", "--id", "AL-1", "--direction", "outgoing"]
        )
        == 0
    )
    assert calls[-1][1] == "/namespaces/ws1/query/relation"
    assert calls[-1][3] and calls[-1][3]["source_ids"] == ["AL-1"]

    # 4. query operator & --describe
    assert (
        cli_main.main(
            [
                *base,
                "query",
                "operator",
                "ServiceApp.search_logs",
                "--app_name",
                "order-svc",
                "--keyword",
                "timeout",
            ]
        )
        == 0
    )
    assert calls[-1][1] == "/namespaces/ws1/query/operator"
    assert calls[-1][3] and calls[-1][3]["operator"] == "ServiceApp.search_logs"
    assert calls[-1][3]["params"] == {"app_name": "order-svc", "keyword": "timeout"}

    assert cli_main.main([*base, "query", "operator", "ServiceApp.search_logs", "--describe"]) == 0
    assert calls[-1][0:2] == ("GET", "/namespaces/ws1/schema/operator/ServiceApp.search_logs")

    # 5. query metric
    assert cli_main.main([*base, "query", "metric", "active_p1_alerts", "--env", "prod"]) == 0
    assert calls[-1][1] == "/namespaces/ws1/query/metric"
    assert calls[-1][3] == {"metric": "active_p1_alerts", "params": {"env": "prod"}}

    # 6. exec plan / run / status / reconcile (+ legacy shorthand `--dry-run`)
    assert cli_main.main([*base, "exec", "plan", "limit_app_traffic", "--qps_limit", "500"]) == 0
    assert calls[-1][1] == "/namespaces/ws1/exec/action"
    assert calls[-1][3] and calls[-1][3]["dry_run"] is True and calls[-1][3]["submit"] is False

    assert cli_main.main([*base, "exec", "limit_app_traffic", "--dry-run", "--qps_limit", "500"]) == 0
    assert calls[-1][3] and calls[-1][3]["dry_run"] is True

    assert cli_main.main([*base, "exec", "run", "limit_app_traffic", "--qps_limit", "500", "--wait"]) == 0
    assert calls[-1][3] and calls[-1][3]["submit"] is True and calls[-1][3]["resume"] is True

    assert cli_main.main([*base, "exec", "status", "req-123"]) == 0
    assert calls[-1][0:2] == ("GET", "/namespaces/ws1/action-requests/req-123")

    assert cli_main.main([*base, "exec", "reconcile", "req-123", "--outcome", "confirmed"]) == 0
    assert calls[-1][0:2] == ("POST", "/namespaces/ws1/action-requests/req-123/reconcile")


def test_skill_auto_sync_only_existing_agents_and_hash_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sync_installed_agent_skills writes only to existing agent homes and skips unchanged files."""
    claude_home = tmp_path / ".claude"
    codex_home = tmp_path / ".codex"
    cursor_home = tmp_path / ".cursor"  # intentionally NOT created
    claude_home.mkdir()
    codex_home.mkdir()

    monkeypatch.setattr(
        cli_skills,
        "_agent_roots_map",
        lambda: {
            "claude": (claude_home, claude_home / "skills"),
            "codex": (codex_home, codex_home / "skills"),
            "cursor": (cursor_home, cursor_home / "skills"),
        },
    )

    first = cli_skills.sync_installed_agent_skills()
    assert set(first["detected_agents"]) == {"claude", "codex"}
    assert len(first["synced"]) == 6  # 3 skills x 2 detected agents
    assert first["unchanged"] == []
    assert not cursor_home.exists()

    # Second run is completely idempotent (0 writes, 6 unchanged)
    second = cli_skills.sync_installed_agent_skills()
    assert second["synced"] == []
    assert len(second["unchanged"]) == 6

    # Mutating one file triggers targeted resync of only that file
    consume_md = claude_home / "skills" / "onto-consume" / "SKILL.md"
    consume_md.write_text("stale content", encoding="utf-8")
    third = cli_skills.sync_installed_agent_skills()
    assert third["synced"] == [str(consume_md)]
    assert "query operator" in consume_md.read_text(encoding="utf-8")


async def test_query_operator_full_lifecycle_mining_execution_probe_mcp_and_live_graph(
    tmp_path: Path,
) -> None:
    """End-to-end: declarative REST operator mined onto ServiceApp -> published -> executed via API & MCP -> probed -> shown in Living Graph."""
    server, port = _start_log_operator_server()
    try:
        db_file = tmp_path / "ops.duckdb"
        conn = duckdb.connect(str(db_file))
        conn.execute(
            """
            CREATE TABLE service_apps (
                app_id VARCHAR PRIMARY KEY,
                app_name VARCHAR,
                status VARCHAR
            );
            INSERT INTO service_apps VALUES
                ('app-1', 'order-svc', 'ACTIVE'),
                ('app-2', 'pay-svc', 'ACTIVE');

            CREATE TABLE alert_events (
                id VARCHAR PRIMARY KEY,
                app_id VARCHAR,
                severity VARCHAR
            );
            INSERT INTO alert_events VALUES
                ('AL-1', 'app-1', 'P1'),
                ('AL-2', 'app-2', 'P2');
            """
        )
        conn.close()

        slug = f"qop-e2e-{uuid.uuid4().hex[:8]}"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (
                await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Query Operator E2E"})
            ).status_code == 201

            db_src = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "Ops DuckDB", "kind": "duckdb", "config": {"path": str(db_file)}},
            )
            assert db_src.status_code == 201
            db_id = db_src.json()["id"]

            rest_src = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Log Search Service",
                    "kind": "rest_api",
                    "config": {
                        "base_url": f"http://127.0.0.1:{port}",
                        "endpoints": [
                            {
                                "name": "search_logs",
                                "kind": "operator",
                                "bound_class": "service_apps",
                                "method": "POST",
                                "path": "/logs/search",
                                "description": "按应用名与时间窗口/TraceId 检索运行日志",
                                "items_path": "items",
                                "param_map": {"app_name": "app_name", "keyword": "keyword"},
                                "input_schema": {
                                    "type": "object",
                                    "properties": {
                                        "app_name": {"type": "string"},
                                        "timestamp": {"type": "string"},
                                        "trace_id": {"type": "string"},
                                        "keyword": {"type": "string"},
                                        "latency_ms": {"type": "number"},
                                    },
                                },
                                "query_contract": {
                                    "required_inputs": ["app_name"],
                                    "required_input_groups": [
                                        {"mode": "any_of", "fields": ["timestamp", "trace_id"]}
                                    ],
                                    "probe_sample_filters": {
                                        "app_name": "order-svc",
                                        "timestamp": "$now-15m",
                                    },
                                },
                            }
                        ],
                    },
                },
            )
            assert rest_src.status_code == 201
            rest_id = rest_src.json()["id"]

            assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{db_id}/scan")).status_code == 200
            assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{rest_id}/scan")).status_code == 200

            # 1. Auto-mine: ServiceApp & AlertEvent as unified objects + search_logs as read-only operator (NO fake AppLog class!)
            mine = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "ops", "ontology_name": "Ops Ontology", "source_ids": [db_id, rest_id]},
            )
            assert mine.status_code == 200
            cs_id = mine.json()["id"]
            cs_detail = (await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_id}")).json()
            class_names = {it["payload_json"]["name"] for it in cs_detail["items"] if it["entity_kind"] == "class"}
            op_items = [it["payload_json"] for it in cs_detail["items"] if it["entity_kind"] == "operator"]
            assert class_names == {"ServiceApp", "AlertEvent"}
            assert len(op_items) == 1
            assert op_items[0]["name"] == "search_logs"
            assert op_items[0]["bound_class_name"] == "ServiceApp"

            # Publish mined changeset + add one governed metric for query metric test
            pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"auto_approve_p2": True, "approve_all_pending": True},
            )
            assert pub.status_code == 200
            assert pub.json()["operators_published"] == 1

            m_prop = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "ontology_slug": "ops",
                    "title": "Add p1 alert metric",
                    "items": [
                        {
                            "entity_kind": "metric",
                            "payload": {
                                "name": "active_p1_alerts",
                                "description": "Active P1 alert count",
                                "sql_expression": "SELECT COUNT(*) AS active_p1_alerts FROM alert_events WHERE severity = 'P1'",
                                "unit": "count",
                            },
                        }
                    ],
                },
            )
            assert m_prop.status_code == 201
            m_cs_id = m_prop.json()["changeset_id"]
            m_cs = (await client.get(f"/api/v1/namespaces/{slug}/changesets/{m_cs_id}")).json()
            for it in m_cs["items"]:
                assert (
                    await client.patch(
                        f"/api/v1/namespaces/{slug}/changesets/{m_cs_id}/items/{it['id']}",
                        json={"decision_status": "approved", "human_rationale": "approve metric"},
                    )
                ).status_code == 200
            assert (
                await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{m_cs_id}/publish",
                    json={"approve_all_pending": True},
                )
            ).status_code == 200

            # 2. Schema progressive disclosure: discover -> show ServiceApp -> schema operator
            disc = (await client.get(f"/api/v1/namespaces/{slug}/schema/discover")).json()
            assert any(o["qualified_name"] == "ServiceApp.search_logs" for o in disc["operators"])
            svc_obj = next(o for o in disc["objects"] if o["name"] == "ServiceApp")
            assert svc_obj["operator_count"] == 1

            show_svc = (await client.get(f"/api/v1/namespaces/{slug}/schema/show/ServiceApp")).json()
            assert show_svc["found"] is True
            assert len(show_svc["operators"]) == 1
            assert show_svc["operators"][0]["qualified_name"] == "ServiceApp.search_logs"

            show_op = (
                await client.get(f"/api/v1/namespaces/{slug}/schema/operator/ServiceApp.search_logs")
            ).json()
            assert show_op["found"] is True
            assert show_op["bound_object"] == "ServiceApp"
            assert "ontopulse query operator ServiceApp.search_logs" in show_op["example_command"]

            # 3. Execute read-only Query Operator: contract guard, typo guard, live execution, 504 error taxonomy
            miss = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/query/operator",
                    json={"operator": "ServiceApp.search_logs", "params": {"app_name": "order-svc"}},
                )
            ).json()
            assert miss["ok"] is False
            assert miss["error_code"] == "MISSING_REQUIRED_INPUT"
            assert "query operator ServiceApp.search_logs" in miss["suggestion"]

            typo = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/query/operator",
                    json={"operator": "ServiceApp.search_logs", "params": {"app_nmae": "order-svc"}},
                )
            ).json()
            assert typo["ok"] is False
            assert typo["error_code"] == "INVALID_FILTER_OPERATOR"
            assert "app_name" in typo["suggestion"]

            ok_res = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/query/operator",
                    json={
                        "operator": "ServiceApp.search_logs",
                        "params": {
                            "app_name": "order-svc",
                            "timestamp": "2026-12-21T10:00:00Z",
                            "keyword": "timeout",
                            "latency_ms:gt": 5000,
                        },
                    },
                )
            ).json()
            assert ok_res["ok"] is True
            assert ok_res["row_count"] == 1
            assert ok_res["rows"][0]["log_id"] == "lg-1"
            assert ok_res["rows"][0]["latency_ms"] == 10012

            err_504 = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/query/operator",
                    json={
                        "operator": "ServiceApp.search_logs",
                        "params": {"app_name": "timeout-app", "trace_id": "tr-1"},
                    },
                )
            ).json()
            assert err_504["ok"] is False
            assert err_504["error_code"] == "UPSTREAM_TIMEOUT"

            # 4. Direct governed metric execution via POST /query/metric
            m_res = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/query/metric",
                    json={"metric": "active_p1_alerts"},
                )
            ).json()
            assert m_res["ok"] is True
            assert m_res["value"] == 1

            # 5. Capability Probe + Semantic Review + Living Graph include the operator
            probe = (
                await client.post(f"/api/v1/namespaces/{slug}/sources/{rest_id}/probe-capabilities")
            ).json()
            assert probe["operators_probed"] == 1
            assert probe["operator_results"][0]["operator"] == "search_logs"
            assert probe["operator_results"][0]["status"] == "healthy"

            sem = (await client.get(f"/api/v1/namespaces/{slug}/semantic-review")).json()
            assert sem["checked"]["operators"] == 1
            assert sem["error_count"] == 0

            lg = (await client.get(f"/api/v1/namespaces/{slug}/live-graph")).json()
            lg_svc = next(c for c in lg["classes"] if c["name"] == "ServiceApp")
            assert len(lg_svc["operators"]) == 1
            assert lg_svc["operators"][0]["qualified_name"] == "ServiceApp.search_logs"
            assert lg_svc["operators"][0]["capability_status"] == "healthy"

            # 6. Symmetrical MCP: initialize instructions, resources/read skill, onto_query_operator, onto_query_metric
            init_res = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/mcp",
                    json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                )
            ).json()
            assert "onto_query_operator" in init_res["result"]["instructions"]

            skill_res = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "resources/read",
                        "params": {"uri": "ontopulse://skill/consume"},
                    },
                )
            ).json()
            assert "query operator" in skill_res["result"]["contents"][0]["text"]

            mcp_op = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "onto_query_operator",
                            "arguments": {
                                "operator": "ServiceApp.search_logs",
                                "params": {"app_name": "order-svc", "trace_id": "tr-1", "keyword": "timeout"},
                            },
                        },
                    },
                )
            ).json()
            assert mcp_op["result"]["structuredContent"]["ok"] is True
            assert mcp_op["result"]["structuredContent"]["row_count"] == 1

            mcp_met = (
                await client.post(
                    f"/api/v1/namespaces/{slug}/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "onto_query_metric", "arguments": {"metric": "active_p1_alerts"}},
                    },
                )
            ).json()
            assert mcp_met["result"]["structuredContent"]["ok"] is True
            assert mcp_met["result"]["structuredContent"]["value"] == 1
    finally:
        server.shutdown()
        server.server_close()
        await dispose_engine()
