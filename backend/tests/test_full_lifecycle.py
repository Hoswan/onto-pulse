"""Full-lifecycle E2E test: Mining -> Co-Curation Q&A -> Publish -> 3-Tier MCP -> Firewall -> Trace Feedback -> Eval -> BYOO."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine
from ontopulse.main import app


@pytest.mark.asyncio
async def test_complete_ontopulse_lifecycle(monkeypatch) -> None:
    ns_slug = f"full-e2e-{uuid.uuid4().hex[:8]}"
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Create namespace & one-click bootstrap OMS Demo (DuckDB + Codebase + PRD Docs + Mining)
            r = await client.post(
                "/api/v1/namespaces", json={"slug": ns_slug, "name": "OMS Full E2E"}
            )
            assert r.status_code == 201

            boot = await client.post(f"/api/v1/namespaces/{ns_slug}/demo/bootstrap")
            assert boot.status_code == 201, boot.text
            boot_data = boot.json()
            assert boot_data["ok"] is True
            cs_id = boot_data["changeset_id"]
            assert boot_data["mining_summary"]["conflicts_total"] >= 2

            # 2. Inspect Changeset Detail -> verify P0 Conflicts & Decision Dossiers with DB/Code/Doc evidences
            cs_resp = await client.get(f"/api/v1/namespaces/{ns_slug}/changesets/{cs_id}")
            assert cs_resp.status_code == 200
            cs_detail = cs_resp.json()
            assert not any(
                i["entity_kind"] == "metric" and i["payload_json"]["name"] == "net_gmv"
                for i in cs_detail["items"]
            )
            metrics_path = f"/api/v1/namespaces/{ns_slug}/metrics"
            assert not (await client.get(metrics_path)).json()
            conflicts = cs_detail["conflicts"]
            conflict_titles = " ".join(c["title"] for c in conflicts)
            assert "9" in conflict_titles  # Undocumented DB enum status=9 detected
            assert "3" in conflict_titles  # Code ARCHIVED vs Doc Settled conflict detected

            # Find the Fulfillment class item
            fulfill_item = next(
                i
                for i in cs_detail["items"]
                if i["entity_kind"] == "class" and i["payload_json"]["name"] == "Fulfillment"
            )
            ev_types = {e["type"] for e in fulfill_item["decision_dossier"]["evidences"]}
            assert {"db_schema", "code_ast", "doc_quote"}.issubset(ev_types)

            # 3. Interactive Co-Curation Q&A with live DuckDB read-only probe
            chat1 = await client.post(
                f"/api/v1/namespaces/{ns_slug}/changesets/{cs_id}/chat",
                json={
                    "message": "为什么把 t_ord_sub 建模为 Fulfillment？顺便查一下 t_ord_sub 的 status 分布",
                    "focus_item_id": fulfill_item["id"],
                },
            )
            assert chat1.status_code == 200, chat1.text
            c1_data = chat1.json()
            assert len(c1_data["probe_results"]) >= 1
            assert any(row["value"] == "9" for row in c1_data["probe_results"][0]["data"])

            # Conversational conflict resolution ("以代码为准，确认通过")
            conflict_item = next(i for i in cs_detail["items"] if i["entity_kind"] == "conflict")
            chat2 = await client.post(
                f"/api/v1/namespaces/{ns_slug}/changesets/{cs_id}/chat",
                json={
                    "message": "以代码为准，确认通过",
                    "focus_item_id": conflict_item["id"],
                },
            )
            assert chat2.status_code == 200
            assert any(p["action"] == "resolve_conflict" for p in chat2.json()["applied_patches"])

            # 4. Publish Changeset (approve remaining items -> live Published Ontology + W3C validation)
            review = f"/api/v1/namespaces/{ns_slug}/changesets/{cs_id}"
            blocked = await client.post(review + "/publish", json={"approve_all_pending": True})
            assert blocked.status_code == 409
            for decision in (await client.get(review)).json()["items"]:
                if decision["decision_status"] == "pending" and (
                    decision["triage_bucket"] == "p0_conflict"
                    or decision["entity_kind"] == "conflict"
                ):
                    response = await client.patch(
                        review + "/items/" + decision["id"],
                        json={"decision_status": "approved", "human_rationale": "已核对当前口径"},
                    )
                    assert response.status_code == 200, response.text
            with monkeypatch.context() as cfg:
                cfg.setattr(get_settings(), "env", "production")
                cfg.setattr(get_settings(), "admin_token", uuid.uuid4().hex)
                cfg.setitem(client.headers, "X-Admin-Token", get_settings().admin_token)
                cfg.setattr(get_settings(), "require_business_checks", True)
                unsigned = await client.post(
                    review + "/publish", json={"approve_all_pending": True}
                )
                assert unsigned.status_code == 409 and "试算摘要" in unsigned.text
                # Model first launch without the demo's built-in accounting reference.
                scenarios = f"/api/v1/namespaces/{ns_slug}/evaluations/scenarios"
                reference = next(
                    sc
                    for sc in (await client.get(scenarios)).json()
                    if sc["name"] == "gmv_tier1_metric"
                )
                removed = await client.delete(scenarios + "/" + reference.pop("id"))
                assert removed.is_success
                unverified = (await client.post(review + "/preview")).json()
                assert (
                    not unverified["ready"]
                    and "请添加至少一个精确业务样本" in unverified["failures"]
                )
                assert not (await client.get(metrics_path)).json()
                assert unverified["after"]["net_gmv_cny"]["field"] == "net_gmv_cny"
                assert unverified["after"]["net_gmv_cny"]["label"] == "有效GMV"
                rejected = await client.post(
                    review + "/publish",
                    json={"approve_all_pending": True, "digest": unverified["digest"]},
                )
                assert rejected.status_code == 409 and "精确业务样本" in rejected.text
                assert (await client.post(scenarios, json=reference)).is_success
                verified = (await client.post(review + "/preview")).json()
                assert verified["ready"] and verified["digest"] != unverified["digest"]
                pub = await client.post(
                    review + "/publish",
                    json={"approve_all_pending": True, "digest": verified["digest"]},
                )
            assert pub.status_code == 200, pub.text
            pub_data = pub.json()
            assert pub_data["classes_published"] >= 3
            assert pub_data["w3c_valid"] is True

            # Verify W3C export includes R2RML TriplesMap for mapped classes
            w3c = await client.get(f"/api/v1/namespaces/{ns_slug}/ontologies/oms-domain/export/w3c")
            assert w3c.status_code == 200
            assert "rr:TriplesMap" in w3c.json()["r2rml_turtle"]

            # 5. Test 3-Tier Retrieval: Tier 1 (0-LLM Metric), Tier 2 (Ontology SQL), Tier 3 (GraphRAG)
            t1 = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/ask",
                json={"question": "帮我查一下当前有效GMV是多少？"},
            )
            assert t1.status_code == 200
            assert t1.json()["tier"] == "tier1_governed_metric"
            assert t1.json()["llm_calls"] == 0
            assert "2620" in t1.json()["answer"]

            t2 = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/ask",
                json={"question": "统计 Fulfillment 的 status 分布"},
            )
            assert t2.status_code == 200
            assert t2.json()["tier"] == "tier2_ontology_sql"
            assert len(t2.json()["data"]) >= 3

            t3 = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/ask",
                json={"question": "履约子单和客户订单之间的业务关系是什么？"},
            )
            assert t3.status_code == 200
            assert t3.json()["tier"] == "tier3_agentic_graphrag"
            assert len(t3.json()["citations"]) >= 1

            # 6. Test Grant Profile + AST SQL Firewall over HTTP & MCP JSON-RPC
            grant_resp = await client.post(
                f"/api/v1/namespaces/{ns_slug}/grants",
                json={
                    "name": "analyst-restricted",
                    "role": "consumer",
                    "table_allowlist": ["t_ord_sub"],
                    "column_denylist": ["tracking_no"],
                },
            )
            assert grant_resp.status_code == 201
            grant_key = grant_resp.json()["api_key"]

            # SELECT * must be blocked because tracking_no is denied
            blocked_sql = await client.post(
                f"/api/v1/namespaces/{ns_slug}/retrieve/sql",
                headers={"X-Grant-Key": grant_key},
                json={"sql": "SELECT * FROM t_ord_sub"},
            )
            assert blocked_sql.status_code == 200
            assert blocked_sql.json()["blocked_by_firewall"] is True

            # Safe query over MCP JSON-RPC succeeds
            mcp_list = await client.post(
                "/api/v1/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert mcp_list.status_code == 200
            tool_names = {t["name"] for t in mcp_list.json()["result"]["tools"]}
            assert {
                "onto_search",
                "onto_traverse",
                "onto_retrieve",
                "onto_execute_sql",
                "onto_report_trace",
            } == tool_names

            mcp_sql = await client.post(
                "/api/v1/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "onto_execute_sql",
                        "arguments": {
                            "namespace_slug": ns_slug,
                            "sql": "SELECT status, COUNT(*) AS cnt FROM t_ord_sub GROUP BY status",
                            "grant_api_key": grant_key,
                        },
                    },
                },
            )
            assert mcp_sql.status_code == 200
            assert mcp_sql.json()["result"]["structuredContent"]["ok"] is True

            # 7. Test Feedback Loop: report trace via MCP -> mine trace -> creates new Changeset
            mcp_trace = await client.post(
                "/api/v1/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "onto_report_trace",
                        "arguments": {
                            "namespace_slug": ns_slug,
                            "question": "计算活跃履约子单数",
                            "sql_executed": "SELECT COUNT(*) FROM t_ord_sub WHERE status != 9",
                            "feedback_signal": "correction",
                            "correction_note": "活跃履约子单必须排除历史迁移状态 status = 9",
                        },
                    },
                },
            )
            assert mcp_trace.json()["result"]["structuredContent"]["ok"] is True

            mine_tr = await client.post(f"/api/v1/namespaces/{ns_slug}/traces/mine")
            assert mine_tr.status_code == 200
            assert mine_tr.json()["proposals_created"] >= 1
            assert mine_tr.json()["changeset_id"] is not None

            # 8. Test Assertion-Based Evaluation Suite & Baseline Regression
            ev1 = await client.post(f"/api/v1/namespaces/{ns_slug}/evaluations/runs", json={})
            assert ev1.status_code == 201
            assert ev1.json()["total_scenarios"] == 2
            assert ev1.json()["score"] == 1.0

            ev2 = await client.post(f"/api/v1/namespaces/{ns_slug}/evaluations/runs", json={})
            assert ev2.status_code == 201
            assert ev2.json()["delta_score"] == 0.0

            # 9. Test Drift Detection & BYOO W3C Turtle Import (verifying is_mapped=False trust boundary)
            drift = await client.get(f"/api/v1/namespaces/{ns_slug}/mining/drift")
            assert drift.status_code == 200
            assert "has_drift" in drift.json()

            ttl_sample = """
            @prefix owl: <http://www.w3.org/2002/07/owl#> .
            @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
            @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
            @prefix ex: <https://example.com/finance#> .

            <https://example.com/finance> a owl:Ontology .
            ex:Invoice a owl:Class ; rdfs:label "Invoice" ; rdfs:comment "Billing invoice" .
            ex:amount a owl:DatatypeProperty ; rdfs:domain ex:Invoice ; rdfs:range xsd:decimal .
            """
            byoo = await client.post(
                f"/api/v1/namespaces/{ns_slug}/ontologies/import/w3c",
                json={
                    "slug": "finance-byoo",
                    "name": "Finance BYOO",
                    "turtle_content": ttl_sample,
                    "publish_immediately": True,
                },
            )
            assert byoo.status_code == 201, byoo.text
            change=f"/api/v1/namespaces/{ns_slug}/changesets/{byoo.json()['changeset_id']}"
            trial=await client.post(change+"/preview")
            assert trial.status_code==200,trial.text
            release=await client.post(change+"/publish",json={"approve_all_pending":True,"digest":trial.json()["digest"]})
            assert release.status_code==200,release.text
            assert byoo.json()["classes_imported"] == 1

            byoo_graph = await client.get(
                f"/api/v1/namespaces/{ns_slug}/ontologies/finance-byoo/graph"
            )
            assert byoo_graph.json()["classes"][0]["is_mapped"] is False
    finally:
        await dispose_engine()
