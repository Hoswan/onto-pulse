"""Tests for verifiable retrieval execution traces, accurate routing, and auto-generated evaluation suites."""

from __future__ import annotations

import uuid
from pathlib import Path

import duckdb
from httpx import ASGITransport, AsyncClient

from ontopulse.core.database import dispose_engine
from ontopulse.main import app


async def test_retrieval_trace_routing_and_eval_auto_generation(tmp_path: Path) -> None:
    try:
        db_file = tmp_path / "billing_eval.duckdb"
        conn = duckdb.connect(str(db_file))
        conn.execute(
            """
            CREATE TABLE t_sub_contract (
                id INTEGER,
                account_id INTEGER,
                status VARCHAR,
                mrr_cents INTEGER,
                is_deleted INTEGER
            );
            INSERT INTO t_sub_contract VALUES
                (1, 10, 'ACTIVE', 100000, 0),
                (2, 10, 'ACTIVE', 65000, 0),
                (3, 11, 'PAST_DUE', 40000, 0),
                (4, 12, 'CHURNED', 20000, 1);
            CREATE TABLE t_ent_account (
                id INTEGER,
                company_name VARCHAR,
                tier VARCHAR
            );
            INSERT INTO t_ent_account VALUES
                (10, 'Acme Corp', 'VIP'),
                (11, 'Beta Inc', 'ENT'),
                (12, 'Gamma LLC', 'SMB');
            """
        )
        conn.close()

        slug = f"eval-trace-{uuid.uuid4().hex[:8]}"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ns = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Eval Trace Test"})
            assert ns.status_code == 201

            # 1. Running eval on an empty namespace MUST NOT return fake 100%
            empty_eval = await client.post(f"/api/v1/namespaces/{slug}/evaluations/runs", json={})
            assert empty_eval.status_code == 201
            empty_body = empty_eval.json()
            assert empty_body["total_scenarios"] == 0
            assert empty_body["score"] == 0.0

            # 2. Register DuckDB source, scan, mine, publish + create a metric whose description mentions "status"
            src = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Billing DuckDB",
                    "kind": "duckdb",
                    "config": {"path": str(db_file)},
                },
            )
            assert src.status_code == 201
            src_id = src.json()["id"]

            scan = await client.post(f"/api/v1/namespaces/{slug}/sources/{src_id}/scan")
            assert scan.status_code == 200

            mine = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "billing", "ontology_name": "Billing Ontology", "source_ids": [src_id]},
            )
            assert mine.status_code == 200
            cs_id = mine.json()["id"]

            pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"auto_approve_p2": True, "approve_all_pending": True},
            )
            assert pub.status_code == 200

            metric = await client.post(
                f"/api/v1/namespaces/{slug}/metrics",
                json={
                    "name": "active_mrr_usd",
                    "synonyms": ["有效MRR", "官方MRR"],
                    "description": "财务官方口径：仅统计 status = 'ACTIVE' 且 is_deleted = 0 的合同 MRR",
                    "sql_dialect": "duckdb",
                    "sql_expression": "SELECT ROUND(SUM(mrr_cents) / 100.0, 2) AS active_mrr_usd FROM t_sub_contract WHERE status = 'ACTIVE' AND is_deleted = 0",
                    "unit": "USD",
                    "publish": True,
                },
            )
            assert metric.status_code == 201
            change=f"/api/v1/namespaces/{slug}/changesets/{metric.json()['changeset_id']}"
            trial=await client.post(change+"/preview")
            assert trial.status_code==200,trial.text
            release=await client.post(change+"/publish",json={"approve_all_pending":True,"digest":trial.json()["digest"]})
            assert release.status_code==200,release.text

            # 3. Tier-1 metric query returns verifiable trace + data_source_name
            ask_t1 = await client.post(
                f"/api/v1/namespaces/{slug}/retrieve/ask",
                json={"question": "当前有效MRR是多少？"},
            )
            assert ask_t1.status_code == 200
            t1_body = ask_t1.json()
            assert t1_body["tier"] == "tier1_governed_metric"
            assert t1_body["llm_calls"] == 0
            assert t1_body["data_source_name"] == "Billing DuckDB"
            assert len(t1_body["trace"]) >= 3
            assert any(st["step"] == "federated_exec" and st["status"] == "ok" for st in t1_body["trace"])

            # 4. Status distribution query MUST NOT falsely match active_mrr_usd via its description
            ask_t2 = await client.post(
                f"/api/v1/namespaces/{slug}/retrieve/ask",
                json={"question": "统计 SubContract 的 status 分布"},
            )
            assert ask_t2.status_code == 200
            t2_body = ask_t2.json()
            assert t2_body["tier"] == "tier2_ontology_sql"
            assert "t_sub_contract" in t2_body["sql"].lower()
            assert len(t2_body["data"]) >= 3
            assert any(st["step"] == "sql_generation" for st in t2_body["trace"])

            # 4b. Question mentioning "EnterpriseAccount" MUST NOT falsely match English "count" substring
            ask_t3 = await client.post(
                f"/api/v1/namespaces/{slug}/retrieve/ask",
                json={"question": "EnterpriseAccount 和 SubContract 之间的业务关系是什么？"},
            )
            assert ask_t3.status_code == 200
            t3_body = ask_t3.json()
            assert t3_body["tier"] == "tier3_agentic_graphrag"
            assert any(st["step"] == "graph_traverse" for st in t3_body["trace"])

            # 5. Running eval now auto-generates real scenarios from published metric + mapped tables and executes them
            ev_run = await client.post(f"/api/v1/namespaces/{slug}/evaluations/runs", json={})
            assert ev_run.status_code == 201
            ev_body = ev_run.json()
            assert ev_body["total_scenarios"] >= 2
            assert ev_body["passed_scenarios"] == ev_body["total_scenarios"]
            assert ev_body["score"] == 1.0
            assert all(r.get("sql") for r in ev_body["results"] if r["tier_used"] != "tier3_agentic_graphrag")
            assert all(r.get("assertions") for r in ev_body["results"])

            # Scenarios endpoint should list the auto-generated scenarios
            sc_list = await client.get(f"/api/v1/namespaces/{slug}/evaluations/scenarios")
            assert sc_list.status_code == 200
            assert len(sc_list.json()) >= 2

            # 6. Test workspace-scoped zero-config MCP endpoint + auto_deny_pii Grant Profile
            grant_res = await client.post(
                f"/api/v1/namespaces/{slug}/grants",
                json={
                    "name": "zero-config-agent",
                    "role": "consumer",
                    "table_allowlist": [],
                    "column_denylist": [],
                    "doc_acl_tags": [],
                    "auto_deny_pii": True,
                },
            )
            assert grant_res.status_code == 201
            grant_id = grant_res.json()["id"]
            grant_key = grant_res.json()["api_key"]

            # Scoped tools/list must expose progressive consumer toolset omitting namespace_slug & grant_api_key
            scoped_list = await client.post(
                f"/api/v1/namespaces/{slug}/mcp",
                headers={"X-Grant-Key": grant_key},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert scoped_list.status_code == 200
            tools = scoped_list.json()["result"]["tools"]
            tool_names = {t["name"] for t in tools}
            assert {
                "onto_resolve",
                "onto_schema_discover",
                "onto_schema_show",
                "onto_schema_wiki",
                "onto_query_object",
                "onto_query_relation",
                "onto_query_operator",
                "onto_query_metric",
                "onto_playbook_search",
                "onto_playbook_show",
                "onto_retrieve",
                "onto_report_trace",
            } == tool_names
            action=await client.post(f"/api/v1/namespaces/{slug}/mcp",headers={"X-Grant-Key":grant_key},json={"method":"tools/call","params":{"name":"onto_exec_action","arguments":{"action_name":"test"}}})
            assert action.json()["error"]["code"]==-32003
            retrieve_tool = next(t for t in tools if t["name"] == "onto_retrieve")
            assert "namespace_slug" not in retrieve_tool["inputSchema"]["required"]
            assert "grant_api_key" not in retrieve_tool["inputSchema"]["properties"]

            # Scoped tools/call works WITHOUT passing namespace_slug or grant_api_key in arguments
            scoped_call = await client.post(
                f"/api/v1/namespaces/{slug}/mcp",
                headers={"Authorization": f"Bearer {grant_key}"},
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "onto_retrieve",
                        "arguments": {"question": "当前有效MRR是多少？"},
                    },
                },
            )
            assert scoped_call.status_code == 200
            sc_content = scoped_call.json()["result"]["structuredContent"]
            assert sc_content["tier"] == "tier1_governed_metric"

            # Revoke grant
            del_grant = await client.delete(f"/api/v1/namespaces/{slug}/grants/{grant_id}")
            assert del_grant.status_code == 200
            assert del_grant.json()["deleted"] is True
    finally:
        await dispose_engine()
