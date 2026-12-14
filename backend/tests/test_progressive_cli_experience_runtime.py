"""End-to-end tests for protocol-transparent schema/query/exec, multi-protocol ExecutionRecipe fast-path, external agent proposals, CLI skills, and Multica-style AgentRuntime dispatch."""

from __future__ import annotations

import uuid
from pathlib import Path

import duckdb
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from ontopulse.cli.config import compact_value, project_fields
from ontopulse.cli.daemon import DetectedCli, build_provider_argv
from ontopulse.cli.main import _parse_dynamic_kv
from ontopulse.cli.skills import install_skills
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.models.orm import PhysicalAsset


async def test_progressive_schema_object_query_experience_and_runtime_dispatch(
    tmp_path: Path,
) -> None:
    try:
        db_file = tmp_path / "ops_runtime.duckdb"
        conn = duckdb.connect(str(db_file))
        conn.execute(
            """
            CREATE TABLE t_ent_account (
                id INTEGER,
                company_name VARCHAR,
                tier VARCHAR,
                owner_email VARCHAR,
                is_deleted INTEGER
            );
            INSERT INTO t_ent_account VALUES
                (10, 'Acme Corp', 'VIP', 'ceo@acme.example', 0),
                (11, 'Beta Inc', 'ENT', 'ops@beta.example', 0),
                (12, 'Deleted Co', 'VIP', 'old@deleted.example', 1);
            """
        )
        conn.close()

        slug = f"rt-exp-{uuid.uuid4().hex[:8]}"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (
                await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Runtime Test"})
            ).status_code == 201

            src = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "Accounts DB", "kind": "duckdb", "config": {"path": str(db_file)}},
            )
            assert src.status_code == 201
            src_id = src.json()["id"]

            assert (
                await client.post(f"/api/v1/namespaces/{slug}/sources/{src_id}/scan")
            ).status_code == 200
            assets_res = await client.get(f"/api/v1/namespaces/{slug}/sources/{src_id}/assets")
            assert assets_res.status_code == 200
            tbl_asset = next(a for a in assets_res.json() if a["name"] == "t_ent_account")

            mine = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={
                    "ontology_slug": "crm",
                    "ontology_name": "CRM Ontology",
                    "source_ids": [src_id],
                },
            )
            assert mine.status_code == 200
            cs_id = mine.json()["id"]
            assert (
                await client.post(
                    f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                    json={"auto_approve_p2": True, "approve_all_pending": True},
                )
            ).status_code == 200

            # 1. L0 schema discover & L1 schema show (zero raw SQL / physical table leakage)
            disc = await client.get(f"/api/v1/namespaces/{slug}/schema/discover")
            assert disc.status_code == 200
            disc_body = disc.json()
            assert any(o["queryable"] for o in disc_body["objects"])
            top_obj_name = next(o["name"] for o in disc_body["objects"] if o["queryable"])

            show = await client.get(f"/api/v1/namespaces/{slug}/schema/show/{top_obj_name}")
            assert show.status_code == 200
            show_body = show.json()
            assert show_body["found"] is True
            assert "relations" in show_body
            assert "groundings" not in show_body  # Hidden from consumers by default

            # 2. Protocol-transparent object query with automatic PII redaction & soft-delete filtering
            q_obj = await client.post(
                f"/api/v1/namespaces/{slug}/query/object",
                json={"class_name": top_obj_name, "filters": {"tier": "VIP"}, "limit": 10},
            )
            assert q_obj.status_code == 200
            q_body = q_obj.json()
            assert q_body["ok"] is True
            assert q_body["row_count"] == 1  # Deleted Co (is_deleted=1) filtered out automatically
            assert q_body["rows"][0]["company_name"] == "Acme Corp"
            assert "owner_email" not in q_body["rows"][0]  # PII auto-redacted!

            # 3. Fast-Path /resolve: first novel question -> context_pack
            res_miss = await client.post(
                f"/api/v1/namespaces/{slug}/resolve",
                json={"intent": "列出所有VIP等级大客户名单"},
            )
            assert res_miss.status_code == 200
            assert res_miss.json()["resolution"] == "context_pack"
            assert res_miss.json()["fast_path"] is False

            # Save & verify a reusable Experience Recipe bound to tbl_asset
            exp = await client.post(
                f"/api/v1/namespaces/{slug}/experiences",
                json={
                    "name": "vip_account_roster",
                    "summary": "查询所有有效 VIP 等级客户列表",
                    "question_patterns": ["VIP等级大客户名单", "所有VIP客户"],
                    "involved_class_names": [top_obj_name],
                    "involved_asset_ids": [tbl_asset["id"]],
                    "verified": True,
                    "steps": [
                        {
                            "id": "s1",
                            "kind": "object_query",
                            "class_name": top_obj_name,
                            "filters": {"tier": "VIP"},
                            "limit": 10,
                        }
                    ],
                },
            )
            assert exp.status_code == 201
            change=f"/api/v1/namespaces/{slug}/changesets/{exp.json()['changeset_id']}"
            trial=await client.post(change+"/preview")
            assert trial.status_code==200,trial.text
            release=await client.post(change+"/publish",json={"approve_all_pending":True,"digest":trial.json()["digest"]})
            assert release.status_code==200,release.text
            exp_id = exp.json()["id"]

            # Second /resolve hits verified experience in 1 step!
            res_hit = await client.post(
                f"/api/v1/namespaces/{slug}/resolve",
                json={"intent": "帮我拉一下所有VIP等级大客户名单"},
            )
            assert res_hit.status_code == 200
            hit_body = res_hit.json()
            assert hit_body["resolution"] == "recipe_hit"
            assert hit_body["fast_path"] is True
            assert hit_body["data"][0]["company_name"] == "Acme Corp"
            assert hit_body["recipe"]["success_count"] == 2

            # Drift invalidation: mark physical asset inactive -> recipe becomes stale automatically
            factory = get_session_factory()
            async with factory() as db:
                await db.execute(
                    update(PhysicalAsset)
                    .where(PhysicalAsset.id == uuid.UUID(tbl_asset["id"]))
                    .values(is_active=False)
                )
                await db.commit()

            drift = await client.get(f"/api/v1/namespaces/{slug}/mining/drift")
            assert drift.status_code == 200
            assert drift.json()["stale_recipes_marked"] >= 1
            exps_after = (await client.get(f"/api/v1/namespaces/{slug}/experiences")).json()
            assert next(e for e in exps_after if e["id"] == exp_id)["trust_status"] == "stale"

            # 4. Governed OntologyAction dry-run & parameter validation
            act = await client.post(
                f"/api/v1/namespaces/{slug}/actions",
                json={
                    "name": "notify_account_owner",
                    "display_name": "通知客户负责人",
                    "description": "向客户负责人发送续约提醒",
                    "input_schema": {"required": ["account_id", "message"]},
                    "binding_kind": "api_endpoint",
                    "binding_spec": {"method": "POST", "path": "/v1/notify"},
                },
            )
            assert act.status_code == 201
            change=f"/api/v1/namespaces/{slug}/changesets/{act.json()['changeset_id']}"
            trial=await client.post(change+"/preview")
            assert trial.status_code==200,trial.text
            release=await client.post(change+"/publish",json={"approve_all_pending":True,"digest":trial.json()["digest"]})
            assert release.status_code==200,release.text

            act_missing = await client.post(
                f"/api/v1/namespaces/{slug}/exec/action",
                json={
                    "action_name": "notify_account_owner",
                    "params": {"account_id": 10},
                    "dry_run": True,
                },
            )
            assert act_missing.json()["ok"] is False

            act_dry = await client.post(
                f"/api/v1/namespaces/{slug}/exec/action",
                json={
                    "action_name": "notify_account_owner",
                    "params": {"account_id": 10, "message": "Renewal due"},
                    "dry_run": True,
                },
            )
            assert act_dry.json()["ok"] is True
            assert act_dry.json()["dry_run"] is True

            # 5. External Coding Agent submits structured proposal into 变更评审
            ext_prop = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "title": "Claude Code 增量挖掘：新增续约规则",
                    "ontology_slug": "crm",
                    "agent_name": "claude-code",
                    "items": [
                        {
                            "entity_kind": "rule",
                            "domain_tag": "crm",
                            "triage_bucket": "p1_core",
                            "payload": {
                                "name": "vip_renewal_sla",
                                "rule_type": "constraint",
                                "description": "VIP 客户需提前 30 天续约提醒",
                                "expression": "tier = 'VIP' => renew_notice_days >= 30",
                            },
                            "rationale": "从本地 PRD 文档中提取",
                            "evidences": [
                                {"type": "doc_section", "ref": "prd.md#L12", "summary": "VIP SLA"}
                            ],
                        }
                    ],
                },
            )
            assert ext_prop.status_code == 201
            proposed_cs_id = ext_prop.json()["changeset_id"]

            # 6. Multica-style AgentRuntime register -> enqueue task -> claim (ephemeral token) -> logs -> complete
            rt = await client.post(
                f"/api/v1/namespaces/{slug}/runtimes/register",
                json={
                    "machine_id": "macbook-pro-01",
                    "hostname": "dev-mac",
                    "provider": "claude",
                    "cli_command": "claude",
                    "cli_version": "2.1.0",
                },
            )
            assert rt.status_code == 201
            rt_id = rt.json()["id"]
            assert rt.json()["status"] == "online"

            task = await client.post(
                f"/api/v1/namespaces/{slug}/tasks",
                json={
                    "task_type": "mine_ontology",
                    "runtime_id": rt_id,
                    "title": "挖掘 CRM 增量规则",
                    "prompt": "扫描仓库并提交变更提案",
                },
            )
            assert task.status_code == 201
            task_id = task.json()["id"]

            claimed = await client.post(
                f"/api/v1/namespaces/{slug}/tasks/claim",
                json={"runtime_id": rt_id},
            )
            assert claimed.status_code == 200
            assert claimed.json()["claimed"] is True
            assert claimed.json()["task_token"].startswith("opt_")

            log_res = await client.post(
                f"/api/v1/namespaces/{slug}/tasks/{task_id}/logs",
                json={"chunk": "[claude] Analyzed 2 tables and submitted proposal"},
            )
            assert log_res.status_code == 200
            assert log_res.json()["status"] == "running"

            token = {"Authorization": "Bearer " + claimed.json()["task_token"]}
            rejected = await client.post(
                f"/api/v1/namespaces/{slug}/tasks/{task_id}/complete",
                headers=token,
                json={"ok": True, "result_changeset_id": proposed_cs_id},
            )
            assert rejected.status_code == 409
            own = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                headers=token,
                json={
                    "title": "current",
                    "ontology_slug": "crm",
                    "items": [{"entity_kind": "rule", "payload": {"name": "review"}}],
                },
            )
            assert own.status_code == 201
            proposed_cs_id = own.json()["changeset_id"]
            done = await client.post(
                f"/api/v1/namespaces/{slug}/tasks/{task_id}/complete",
                json={
                    "ok": True,
                    "result_summary": "Submitted 1 rule proposal",
                    "result_changeset_id": proposed_cs_id,
                },
            )
            assert done.status_code == 200
            assert done.json()["status"] == "completed"
            assert (
                await client.get(f"/api/v1/namespaces/{slug}/sources", headers=token)
            ).status_code == 401
            assert done.json()["result_changeset_id"] == proposed_cs_id

            # Runtime should be back online after task completes
            rts = (await client.get(f"/api/v1/namespaces/{slug}/runtimes")).json()
            assert next(r for r in rts if r["id"] == rt_id)["status"] == "online"

    finally:
        await dispose_engine()


def test_cli_helpers_and_portable_skill_installer(tmp_path: Path) -> None:
    assert _parse_dynamic_kv(["--status", "ACTIVE", "--limit=10", "--dry-run"]) == {
        "status": "ACTIVE",
        "limit": 10,
        "dry_run": True,
    }
    assert compact_value({"a": 1, "b": "", "c": [], "d": {"x": None}}) == {"a": 1}
    assert project_fields({"rows": [{"id": 1, "name": "A", "extra": 9}]}, ["id", "name"]) == {
        "rows": [{"id": 1, "name": "A"}]
    }
    installed = install_skills(mode="all", base_dir_override=tmp_path / "skills")
    assert len(installed) == 3
    assert all(Path(p).exists() for p in installed)
    argv = build_provider_argv(DetectedCli("codex", "codex", "/usr/bin/codex", "1.0"), "mine now")
    assert argv[:2] == ["/usr/bin/codex", "exec"] and argv[-1] == "mine now"
    assert "--ephemeral" in argv and "workspace-write" in argv
