"""Tests for Keep-Data-In-Place Federation (PostgreSQL pushdown, REST/OpenAPI, External MCP), Doc Upload, and PII redaction."""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine
from ontopulse.core.llm import redact_pii_text
from ontopulse.main import app


class _MockEnterpriseHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:
        if self.path == "/openapi.json":
            spec = {
                "openapi": "3.0.0",
                "info": {"title": "MockERP", "version": "1.0"},
                "paths": {
                    "/api/inventory": {
                        "get": {
                            "operationId": "listInventory",
                            "summary": "List warehouse inventory",
                            "responses": {
                                "200": {
                                    "description": "OK",
                                    "content": {
                                        "application/json": {
                                            "schema": {"items": {"$ref": "#/components/schemas/Inventory"}}
                                        }
                                    },
                                }
                            },
                        }
                    }
                },
                "components": {
                    "schemas": {
                        "Inventory": {
                            "type": "object",
                            "properties": {
                                "sku": {"type": "string"},
                                "qty": {"type": "integer"},
                            },
                        }
                    }
                },
            }
            self._send_json(spec)
        elif self.path == "/api/inventory":
            self._send_json([{"sku": "SKU-100", "qty": 42}, {"sku": "SKU-200", "qty": 17}])
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id", 1)

        if method == "initialize":
            self._send_json({"jsonrpc": "2.0", "id": req_id, "result": {"serverInfo": {"name": "ticket-mcp"}}})
        elif method == "tools/list":
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "get_ticket_summary",
                                "description": "Get live open support ticket summary",
                                "inputSchema": {"type": "object", "properties": {"priority": {"type": "string"}}},
                            },
                            {
                                "name": "delete_ticket",
                                "description": "Dangerous mutating tool",
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                        ]
                    },
                }
            )
        elif method == "tools/call":
            t_name = (body.get("params") or {}).get("name")
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "structuredContent": {"tool": t_name, "open_tickets": 12, "p0_incidents": 1}
                    },
                }
            )
        else:
            self._send_json({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})

    def _send_json(self, obj: object) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def test_pii_redaction_for_llm() -> None:
    masked = redact_pii_text("Contact alice@corp.com or 13812345678 for invoice details.")
    assert "alice@corp.com" not in masked
    assert "13812345678" not in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED_PHONE]" in masked


@pytest.mark.asyncio
async def test_keep_data_in_place_pg_rest_mcp_and_doc_upload() -> None:
    # Start ephemeral mock HTTP server hosting both OpenAPI REST API and External MCP JSON-RPC
    server = HTTPServer(("127.0.0.1", 0), _MockEnterpriseHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    ns_slug = f"fed-e2e-{uuid.uuid4().hex[:8]}"
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post("/api/v1/namespaces", json={"slug": ns_slug, "name": "Federation Test"})
            assert r.status_code == 201

            # 1. PostgreSQL Keep-Data-In-Place Direct Read-Only Pushdown
            pg_url = get_settings().database_sync_url
            pg_test = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources/test-config",
                json={"kind": "postgres", "config": {"url": pg_url}},
            )
            assert pg_test.status_code == 200
            assert pg_test.json()["ok"] is True

            pg_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "self-pg",
                    "kind": "postgres",
                    "config": {"url": pg_url},
                    "scope_filter": {"include_tables": ["namespaces"], "enable_profiling": False},
                },
            )
            assert pg_src.status_code == 201
            pg_scan = await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{pg_src.json()['id']}/scan")
            assert pg_scan.status_code == 200

            pg_sql = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/sql",
                json={"sql": f"SELECT slug, name FROM namespaces WHERE slug = '{ns_slug}'"},
            )
            assert pg_sql.status_code == 200
            pg_data = pg_sql.json()
            assert pg_data["ok"] is True
            assert pg_data["execution_mode"] == "direct_readonly_postgres"
            assert pg_data["rows"][0]["slug"] == ns_slug

            # 2. REST / OpenAPI Keep-Data-In-Place Source -> Mine -> Publish -> Live Tier 2 GET Federation
            api_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "mock-erp-api",
                    "kind": "rest_api",
                    "config": {"base_url": f"http://127.0.0.1:{port}", "openapi_url": f"http://127.0.0.1:{port}/openapi.json"},
                },
            )
            assert api_src.status_code == 201
            assert (await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{api_src.json()['id']}/scan")).status_code == 200

            # 3. External MCP Server Source -> Scan -> Verify Mutating Tool Blocked -> Live Tier 2 MCP Federation
            mcp_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "mock-ticket-mcp",
                    "kind": "mcp_server",
                    "config": {"endpoint_url": f"http://127.0.0.1:{port}/mcp"},
                },
            )
            assert mcp_src.status_code == 201
            mcp_id = mcp_src.json()["id"]
            assert (await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{mcp_id}/scan")).status_code == 200

            # Verify safety guard blocks mutating upstream MCP tool
            bad_probe = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources/{mcp_id}/probe",
                json={"action": "call_tool", "params": {"tool_name": "delete_ticket", "arguments": {}}},
            )
            assert bad_probe.json()["ok"] is False

            # Mine API + MCP sources & publish
            mine_res = await client.post(
                f"/api/v1/namespaces/{ns_slug}/mining/run",
                json={
                    "ontology_slug": "federated-ops",
                    "ontology_name": "Federated Ops Ontology",
                    "source_ids": [api_src.json()["id"], mcp_id],
                },
            )
            assert mine_res.status_code == 200
            cs_id = mine_res.json()["id"]

            pub = await client.post(
                f"/api/v1/namespaces/{ns_slug}/changesets/{cs_id}/publish",
                json={"auto_approve_p2": True, "approve_all_pending": True},
            )
            assert pub.status_code == 200
            assert pub.json()["classes_published"] >= 2

            # Tier 2 live REST API federation (zero data moved)
            ask_api = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/ask",
                json={"question": "查询 Inventory 仓库库存明细"},
            )
            assert ask_api.status_code == 200
            assert ask_api.json()["tier"] == "tier2_federated_api"
            assert any(row["sku"] == "SKU-100" for row in ask_api.json()["data"])

            # Tier 2 live External MCP federation (zero data moved)
            ask_mcp = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/ask",
                json={"question": "查询 GetTicketSummary 工单汇总"},
            )
            assert ask_mcp.status_code == 200
            assert ask_mcp.json()["tier"] == "tier2_federated_mcp"
            assert ask_mcp.json()["data"]["open_tickets"] == 12

            # 4. Direct Multipart Document Upload from Web UI
            up_res = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources/upload-docs",
                data={"name": "uploaded-sop", "description": "Direct uploaded SOP"},
                files=[("files", ("policy.md", b"# Refund Policy\nAll refunds > 500 CNY require manager approval.", "text/markdown"))],
            )
            assert up_res.status_code == 201, up_res.text
            assert up_res.json()["scan_summary"]["chunks_upserted"] >= 1

            # 5. Hot LLM Settings endpoint
            llm_get = await client.get("/api/v1/system/llm")
            assert llm_get.status_code == 200
            assert "llm_model" in llm_get.json()
    finally:
        server.shutdown()
        server.server_close()
        await dispose_engine()
