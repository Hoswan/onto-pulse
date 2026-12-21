"""End-to-end tests for whole-document Playbooks, 5-primitive Concept Wikis, reverse-association updates, and trace distillation."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import duckdb
import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.cli import main as cli_main
from ontopulse.core.database import dispose_engine
from ontopulse.main import create_app


def _build_duckdb(path: Path) -> None:
    con = duckdb.connect(str(path))
    con.execute(
        """
        CREATE TABLE service_apps (
            app_id VARCHAR PRIMARY KEY,
            app_name VARCHAR NOT NULL,
            status VARCHAR NOT NULL,
            tier VARCHAR NOT NULL
        );
        INSERT INTO service_apps VALUES
            ('app-ord-01', 'order-settlement-svc', 'ACTIVE', 'P0'),
            ('app-pay-01', 'payment-gateway-svc', 'DEGRADED', 'P0');

        CREATE TABLE alert_events (
            alert_id VARCHAR PRIMARY KEY,
            app_id VARCHAR NOT NULL,
            alert_type VARCHAR NOT NULL,
            severity VARCHAR NOT NULL
        );
        INSERT INTO alert_events VALUES
            ('AL-20261221-01', 'app-ord-01', 'p99_latency_spike', 'P1');
        """
    )
    con.close()


@pytest.mark.asyncio
async def test_wiki_synthesis_reverse_association_playbook_extraction_and_mcp_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "ops.duckdb"
    _build_duckdb(db_file)
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()

    app = create_app()
    slug = f"pb-wiki-{uuid.uuid4().hex[:8]}"

    try:
      async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Create workspace + DuckDB source ONLY (no documents yet!)
        r = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Playbook & Wiki E2E"})
        assert r.status_code == 201

        src = (
            await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Ops CMDB",
                    "kind": "duckdb",
                    "description": "Core service & alert tables",
                    "config": {"path": str(db_file)},
                },
            )
        ).json()
        assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{src['id']}/scan")).status_code == 200

        # 2. First mining pass without docs -> auto-synthesizes human/Agent-readable Concept Wikis
        cs1 = (
            await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "ops-domain", "ontology_name": "Ops Domain"},
            )
        ).json()
        assert cs1["summary_json"]["wikis_mined"] >= 2

        pub1 = (
            await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs1['id']}/publish",
                json={"approve_all_pending": True},
            )
        ).json()
        assert pub1["wikis_published"] >= 2

        # Verify schema show returns lightweight wiki pointers (not full markdown)
        show_app = (await client.get(f"/api/v1/namespaces/{slug}/schema/show/ServiceApp")).json()
        assert show_app["found"] is True
        assert len(show_app["wiki"]) == 1
        assert show_app["wiki"][0]["origin"] == "synthesized"
        assert "content_markdown" not in show_app["wiki"][0]

        # Verify full Concept Wiki endpoint returns complete synthesized Markdown
        wiki_app = (await client.get(f"/api/v1/namespaces/{slug}/schema/wiki/ServiceApp")).json()
        assert wiki_app["found"] is True
        assert wiki_app["primary_wiki"]["origin"] == "synthesized"
        assert "ServiceApp" in wiki_app["primary_wiki"]["content_markdown"]
        assert "ACTIVE" in wiki_app["primary_wiki"]["content_markdown"]

        # Human pins AlertEvent Wiki so later docs trigger conflict instead of silent overwrite
        wiki_alert = (await client.get(f"/api/v1/namespaces/{slug}/schema/wiki/AlertEvent")).json()
        assert wiki_alert["found"] is True
        alert_wiki_slug = wiki_alert["primary_wiki"]["slug"]
        pin_res = await client.patch(
            f"/api/v1/namespaces/{slug}/playbooks/{alert_wiki_slug}",
            json={
                "content_markdown": "# AlertEvent 人工锁定口径\n\n仅统计 P0/P1 生产告警，不含压测演练告警。",
                "human_pinned": True,
            },
        )
        assert pin_res.status_code == 200
        assert pin_res.json()["doc"]["human_pinned"] is True

        # 3. Later, user adds a multi-concept master doc AND a procedural troubleshooting Playbook
        (docs_dir / "domain_glossary.md").write_text(
            """# 运维核心概念总规范

## ServiceApp 核心应用服务口径
`ServiceApp` 表示生产微服务应用单元。
- `ACTIVE`：正常对外提供流量；
- `DEGRADED`：处于只读降级态，禁止叠加高风险发布动作。
- 权威负责团队字段以 CMDB 登记为准。

## AlertEvent 生产告警口径
`AlertEvent` 记录监控系统触发的实时异常事件，包含 `p99_latency_spike` 与 `error_rate_high`。
""",
            encoding="utf-8",
        )
        (docs_dir / "slow_query_playbook.md").write_text(
            """# 慢查询超时排障手册

适用场景：当 ServiceApp 触发 `p99_latency_spike` 告警或出现 `UPSTREAM_TIMEOUT` 时启用本手册。

## 步骤 1：确认告警锚点
查询 `AlertEvent` 获取告警时间窗与目标 `app_id`。

## 步骤 2：定位归属应用与状态
检查 `ServiceApp` 状态是否为 `ACTIVE` 或 `DEGRADED`。

## 步骤 3：核对窗口内外日志
对比告警窗口内与窗口后的慢查询日志，核实是否缺少索引。

## 步骤 4：受控止血护栏
严禁在未核验影响面前直接执行全站限流，必须先运行 `exec plan` 护栏预检。
""",
            encoding="utf-8",
        )

        doc_src = (
            await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Ops Docs & Playbooks",
                    "kind": "documents",
                    "description": "Master glossary and troubleshooting playbook",
                    "config": {"path": str(docs_dir)},
                },
            )
        ).json()
        assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{doc_src['id']}/scan")).status_code == 200

        # 4. Re-mine -> reverse-association upgrades ServiceApp Wiki (synthesized -> extracted),
        #    extracts whole-doc Playbook, and raises P0 conflict for human-pinned AlertEvent Wiki!
        cs2 = (
            await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "ops-domain", "ontology_name": "Ops Domain"},
            )
        ).json()
        assert cs2["summary_json"]["playbooks_mined"] >= 1
        assert cs2["summary_json"]["wikis_upgraded"] >= 1

        cs2_detail = (await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs2['id']}")).json()
        conflict_titles = [c["title"] for c in cs2_detail["conflicts"]]
        assert any("AlertEvent" in t for t in conflict_titles)

        # Resolve conflict by keeping human-pinned AlertEvent wiki
        for it in cs2_detail["items"]:
            if it["entity_kind"] == "conflict":
                await client.patch(
                    f"/api/v1/namespaces/{slug}/changesets/{cs2['id']}/items/{it['id']}",
                    json={"decision_status": "rejected", "human_rationale": "保留人工锁定口径"},
                )

        pub2 = (
            await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs2['id']}/publish",
                json={"approve_all_pending": True},
            )
        ).json()
        assert pub2["playbooks_published"] >= 1
        assert pub2["wikis_published"] >= 1

        # Verify ServiceApp Wiki upgraded from synthesized -> extracted with master-doc anchor
        wiki_app_after = (await client.get(f"/api/v1/namespaces/{slug}/schema/wiki/ServiceApp")).json()
        assert wiki_app_after["primary_wiki"]["origin"] == "extracted"
        assert "禁止叠加高风险发布动作" in wiki_app_after["primary_wiki"]["content_markdown"]
        assert any("domain_glossary.md" in a for a in wiki_app_after["primary_wiki"]["source_anchors"])

        # Verify human-pinned AlertEvent Wiki was preserved untouched
        wiki_alert_after = (await client.get(f"/api/v1/namespaces/{slug}/schema/wiki/AlertEvent")).json()
        assert "仅统计 P0/P1 生产告警" in wiki_alert_after["primary_wiki"]["content_markdown"]

        # 5. Verify resolve surfaces matched_playbooks, and playbook show returns FULL untruncated steps
        res_intent = (
            await client.post(
                f"/api/v1/namespaces/{slug}/resolve",
                json={"intent": "ServiceApp 出现 p99_latency_spike 慢查询超时怎么排查？"},
            )
        ).json()
        assert len(res_intent["matched_playbooks"]) >= 1
        pb_slug = res_intent["matched_playbooks"][0]["slug"]

        pb_search = (
            await client.post(
                f"/api/v1/namespaces/{slug}/playbooks/search",
                json={"query": "慢查询超时排障"},
            )
        ).json()
        assert pb_search["count"] >= 1
        assert pb_search["playbooks"][0]["slug"] == pb_slug

        pb_full = (await client.get(f"/api/v1/namespaces/{slug}/playbooks/{pb_slug}")).json()
        assert pb_full["found"] is True
        md = pb_full["playbook"]["content_markdown"]
        # Whole-document integrity: step 1 AND final step 4 guardrail are both intact!
        assert "步骤 1" in md and "步骤 4" in md and "严禁在未核验影响面前直接执行全站限流" in md
        bound_names = {b["target_name"] for b in pb_full["playbook"]["bindings"]}
        assert "ServiceApp" in bound_names

        # 6. Verify Wikis also attach cleanly to Operator, Relation, Metric, and Action
        for tk, tn in [("relation", "ALERT_BELONGS_TO_APP"), ("operator", "ServiceApp.search_logs"), ("metric", "active_p1_alerts"), ("action", "limit_app_traffic")]:
            save_r = await client.post(
                f"/api/v1/namespaces/{slug}/playbooks",
                json={
                    "kind": "wiki",
                    "title": f"{tn} 说明",
                    "summary": f"{tn} 权威参考",
                    "content_markdown": f"# {tn}\n\n完整业务口径说明 for `{tk}`.",
                    "bindings": [{"target_kind": tk, "target_name": tn, "binding_role": "primary_wiki"}],
                },
            )
            assert save_r.status_code == 201

        wikis_all = (await client.get(f"/api/v1/namespaces/{slug}/wikis")).json()
        assert wikis_all["count"] >= 6

        # 7. Verify MCP tools: onto_playbook_search, onto_playbook_show, onto_schema_wiki
        mcp_search = (
            await client.post(
                f"/api/v1/namespaces/{slug}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {"name": "onto_playbook_search", "arguments": {"query": "慢查询超时"}},
                },
            )
        ).json()
        assert mcp_search["result"]["structuredContent"]["count"] >= 1

        mcp_show = (
            await client.post(
                f"/api/v1/namespaces/{slug}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "onto_playbook_show", "arguments": {"slug": pb_slug}},
                },
            )
        ).json()
        assert "步骤 4" in mcp_show["result"]["structuredContent"]["playbook"]["content_markdown"]

        mcp_wiki = (
            await client.post(
                f"/api/v1/namespaces/{slug}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {"name": "onto_schema_wiki", "arguments": {"name": "ServiceApp"}},
                },
            )
        ).json()
        assert mcp_wiki["result"]["structuredContent"]["found"] is True
        assert "禁止叠加高风险发布动作" in mcp_wiki["result"]["structuredContent"]["primary_wiki"]["content_markdown"]

        # 8. Verify CLI commands (`schema wiki`, `playbook list/search/show`) route cleanly
        calls: list[tuple[str, str]] = []

        def fake_api_request(_prof: Any, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
            calls.append((method, path))
            if path.endswith("/schema/wiki/ServiceApp"):
                return wiki_app_after
            if path.endswith("/playbooks"):
                return {"playbooks": pb_search["playbooks"], "count": pb_search["count"]}
            if path.endswith("/playbooks/search"):
                return pb_search
            if path.endswith(f"/playbooks/{pb_slug}"):
                return pb_full
            return {"ok": True}

        monkeypatch.setattr(cli_main, "api_request", fake_api_request)
        assert cli_main.main(["--workspace", slug, "schema", "wiki", "ServiceApp", "--json"]) == 0
        assert cli_main.main(["--workspace", slug, "playbook", "list", "--json"]) == 0
        assert cli_main.main(["--workspace", slug, "playbook", "search", "慢查询超时", "--json"]) == 0
        assert cli_main.main(["--workspace", slug, "playbook", "show", pb_slug, "--json"]) == 0
        assert ("GET", f"/namespaces/{slug}/schema/wiki/ServiceApp") in calls
        assert ("POST", f"/namespaces/{slug}/playbooks/search") in calls
        assert ("GET", f"/namespaces/{slug}/playbooks/{pb_slug}") in calls

        # 9. Verify atomic revision rollback restores prior Wiki version (v1 synthesized)
        v_now = pub2["published_version"]
        restore_res = await client.post(
            f"/api/v1/namespaces/{slug}/ontologies/ops-domain/versions/1/restore?expected_version={v_now}"
        )
        assert restore_res.status_code == 200
        wiki_restored = (await client.get(f"/api/v1/namespaces/{slug}/schema/wiki/ServiceApp")).json()
        assert wiki_restored["found"] is True
        assert wiki_restored["primary_wiki"]["origin"] == "synthesized"

    finally:
        await dispose_engine()


@pytest.mark.asyncio
async def test_living_graph_distill_playbooks_from_verified_traces() -> None:
    app = create_app()
    slug = f"pb-distill-{uuid.uuid4().hex[:8]}"

    try:
      async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (
            await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Trace Distill E2E"})
        ).status_code == 201

        # Propose & publish a minimal ontology so Changeset has a target ontology
        prop = (
            await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "title": "Seed ServiceApp",
                    "ontology_slug": "sre-ops",
                    "items": [
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "ServiceApp",
                                "display_name": "应用服务",
                                "identifier_field": "app_id",
                                "properties": [{"name": "app_id", "xsd_type": "xsd:string"}],
                            },
                        }
                    ],
                },
            )
        ).json()
        assert (
            await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{prop['changeset_id']}/publish",
                json={"approve_all_pending": True},
            )
        ).status_code == 200

        # Report a verified multi-step investigation trace
        tr_res = await client.post(
            f"/api/v1/namespaces/{slug}/traces",
            json={
                "question": "为什么告警 AL-20261221-99 导致 order-settlement-svc 接口超时？",
                "answer": "经核查 v2.14.0 变更未建索引引发慢查询超时，已执行限流止血。",
                "feedback_signal": "positive",
                "agent_name": "codex-consumer",
                "retrieved_entities": ["ServiceApp", "AlertEvent"],
                "tools_called": [
                    {"tool": "onto_query_object", "args": {"class_name": "AlertEvent", "filters": {"id": "AL-20261221-99"}}},
                    {"tool": "onto_query_relation", "args": {"source_class": "AlertEvent", "relation_name": "ALERT_BELONGS_TO_APP"}},
                    {"tool": "onto_query_operator", "args": {"operator": "ServiceApp.search_logs", "params": {"app_name": "order-settlement-svc"}}},
                    {"tool": "onto_exec_action", "args": {"action_name": "limit_app_traffic"}},
                ],
            },
        )
        assert tr_res.status_code == 201

        # Trigger Living Graph Playbook distillation
        dist = (
            await client.post(f"/api/v1/namespaces/{slug}/playbooks/distill", json={"min_steps": 2})
        ).json()
        assert dist["playbooks_proposed"] == 1
        assert dist["changeset_id"] is not None

        # Publish the distilled Playbook Changeset
        pub = (
            await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{dist['changeset_id']}/publish",
                json={"approve_all_pending": True},
            )
        ).json()
        assert pub["playbooks_published"] == 1

        pb_slug = dist["playbooks"][0]["slug"]
        pb_detail = (await client.get(f"/api/v1/namespaces/{slug}/playbooks/{pb_slug}")).json()
        assert pb_detail["found"] is True
        pb = pb_detail["playbook"]
        assert pb["origin"] == "trace_mined"
        assert len(pb["steps"]) == 4
        # Concrete incident ID should be generalized to <id> for reuse
        assert "<id>" in pb["content_markdown"]
        assert "AL-20261221-99" not in pb["content_markdown"]
        binding_pairs = {(b["target_kind"], b["target_name"]) for b in pb["bindings"]}
        assert ("operator", "ServiceApp.search_logs") in binding_pairs
        assert ("action", "limit_app_traffic") in binding_pairs

        # Semantic review should report playbooks count cleanly
        sem = (await client.get(f"/api/v1/namespaces/{slug}/semantic-review")).json()
        assert sem["checked"]["playbooks"] >= 1
        assert json.dumps(sem)
    finally:
        await dispose_engine()
