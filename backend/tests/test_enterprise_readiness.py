"""E2E tests for Enterprise Readiness: persisted LLM/Alert/OIDC settings, Source/Workspace/Playbook CRUD, Export/Import, /metrics & /readyz."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import delete

from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.core.llm import _RUNTIME_LLM_OVERRIDES
from ontopulse.models.orm import Alert, Namespace, SystemSetting


@pytest.mark.asyncio
async def test_enterprise_crud_persistence_export_import_and_observability() -> None:
    from ontopulse.main import app

    slug_src = f"ent-src-{uuid.uuid4().hex[:8]}"
    slug_dst = f"ent-dst-{uuid.uuid4().hex[:8]}"
    await dispose_engine()

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=30.0,
        ) as client:
            # 1. /readyz and Prometheus /metrics
            r_ready = await client.get("/readyz")
            assert r_ready.status_code == 200
            assert r_ready.json()["status"] == "ok"

            r_metrics = await client.get("/metrics")
            assert r_metrics.status_code == 200
            assert "ontopulse_up 1" in r_metrics.text
            assert "ontopulse_namespaces_total" in r_metrics.text

            # 2. Persisted LLM config survives in-process cache wipe
            r_llm_put = await client.put(
                "/api/v1/system/llm",
                json={
                    "llm_base_url": "https://api.example-llm.test/v1",
                    "llm_api_key": "sk-test-persist-secret-1234",
                    "llm_model": "gpt-4o-mini",
                    "embedding_model": "text-embedding-3-small",
                },
            )
            assert r_llm_put.status_code == 200, r_llm_put.text
            assert r_llm_put.json()["has_api_key"] is True
            assert r_llm_put.json()["llm_api_key"] == "******"

            _RUNTIME_LLM_OVERRIDES.clear()
            r_llm_get = await client.get("/api/v1/system/llm")
            assert r_llm_get.status_code == 200
            assert r_llm_get.json()["llm_base_url"] == "https://api.example-llm.test/v1"
            assert r_llm_get.json()["llm_model"] == "gpt-4o-mini"
            assert r_llm_get.json()["has_api_key"] is True

            # 3. Alert Channels + OIDC Group Mappings persistence
            r_ch = await client.put(
                "/api/v1/system/alert-channels",
                json={
                    "channels": [
                        {
                            "id": "dt-ops",
                            "name": "SRE 钉钉群",
                            "kind": "dingtalk",
                            "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=demo",
                            "secret": "SEC_demo_secret",
                            "enabled": True,
                            "topics": ["source_sync_failed"],
                        }
                    ]
                },
            )
            assert r_ch.status_code == 200, r_ch.text
            assert r_ch.json()["channels"][0]["has_secret"] is True
            assert r_ch.json()["channels"][0]["secret"] == "******"

            r_oidc = await client.put(
                "/api/v1/system/oidc-mappings",
                json={
                    "mappings": [
                        {"group": "data-platform-eng", "workspace_slug": slug_src, "role": "data_engineer"}
                    ]
                },
            )
            assert r_oidc.status_code == 200
            assert r_oidc.json()["mappings"][0]["role"] == "data_engineer"

            # 4. Workspace Create + Rename (PATCH)
            r_ns = await client.post("/api/v1/namespaces", json={"slug": slug_src, "name": "Old Name"})
            assert r_ns.status_code == 201, r_ns.text
            r_ns_patch = await client.patch(
                f"/api/v1/namespaces/{slug_src}",
                json={"name": "Renamed Enterprise Space", "description": "Production domain"},
            )
            assert r_ns_patch.status_code == 200, r_ns_patch.text
            assert r_ns_patch.json()["name"] == "Renamed Enterprise Space"

            # 5. DataSource Create + PATCH (secret-preserving merge) + DELETE
            r_src = await client.post(
                f"/api/v1/namespaces/{slug_src}/sources",
                json={
                    "name": "pg-core",
                    "kind": "postgres",
                    "config": {
                        "host": "db-old.internal",
                        "port": 5432,
                        "database": "core",
                        "username": "ro",
                        "password": "original-secret-password",
                    },
                },
            )
            assert r_src.status_code == 201, r_src.text
            src_id = r_src.json()["id"]

            r_src_patch = await client.patch(
                f"/api/v1/namespaces/{slug_src}/sources/{src_id}",
                json={
                    "name": "pg-core-v2",
                    "config": {
                        "host": "db-new.internal",
                        "password": "******",
                    },
                },
            )
            assert r_src_patch.status_code == 200, r_src_patch.text
            assert r_src_patch.json()["name"] == "pg-core-v2"
            assert r_src_patch.json()["config_redacted"]["host"] == "db-new.internal"

            r_src_del = await client.delete(f"/api/v1/namespaces/{slug_src}/sources/{src_id}")
            assert r_src_del.status_code == 200
            assert r_src_del.json()["deleted"] is True

            # 6. Playbook Create + Delete + Eval + View -> Full Workspace Export & Import
            r_pb = await client.post(
                f"/api/v1/namespaces/{slug_src}/playbooks",
                json={
                    "slug": "pb-incident-check",
                    "kind": "playbook",
                    "title": "订单异常排查手册",
                    "summary": "排查订单状态不一致的标准步骤",
                    "content_markdown": "# 步骤\n\n1. 查询订单状态",
                    "triggers": ["订单异常"],
                },
            )
            assert r_pb.status_code == 201, r_pb.text

            r_view = await client.post(
                f"/api/v1/namespaces/{slug_src}/views",
                json={"slug": "order-ops", "name": "订单域", "description": "核心视图", "class_names": []},
            )
            assert r_view.status_code == 201, r_view.text

            r_eval = await client.post(
                f"/api/v1/namespaces/{slug_src}/evaluations/scenarios",
                json={"name": "exp_case_1", "suite": "smoke", "question": "订单总数是多少？"},
            )
            assert r_eval.status_code == 201, r_eval.text

            r_export = await client.get(f"/api/v1/namespaces/{slug_src}/export")
            assert r_export.status_code == 200, r_export.text
            bundle = r_export.json()
            assert bundle["schema_version"] == "ontopulse.workspace.v1"
            assert len(bundle["views"]) == 1
            assert len(bundle["knowledge_docs"]) == 1
            assert len(bundle["eval_scenarios"]) == 1

            # Import bundle into fresh target workspace
            r_dst = await client.post("/api/v1/namespaces", json={"slug": slug_dst, "name": "Staging Copy"})
            assert r_dst.status_code == 201
            r_imp = await client.post(
                f"/api/v1/namespaces/{slug_dst}/import",
                json={"bundle": bundle, "overwrite_existing": True},
            )
            assert r_imp.status_code == 201, r_imp.text
            assert r_imp.json()["views_imported"] == 1
            assert r_imp.json()["docs_imported"] == 1
            assert r_imp.json()["eval_scenarios_imported"] == 1

            # Delete Playbook
            r_pb_del = await client.delete(f"/api/v1/namespaces/{slug_src}/playbooks/pb-incident-check")
            assert r_pb_del.status_code == 200
            assert r_pb_del.json()["deleted"] is True

            # 7. Alert acknowledge/resolve workflow
            ns_id = uuid.UUID(r_ns.json()["id"])
            async with get_session_factory()() as db:
                al = Alert(namespace_id=ns_id, topic="source_sync_failed", subject="pg-core")
                db.add(al)
                await db.commit()
                alert_id = str(al.id)

            r_al_list = await client.get(f"/api/v1/namespaces/{slug_src}/alerts")
            assert r_al_list.status_code == 200
            assert r_al_list.json()[0]["status"] == "open"

            r_al_ack = await client.patch(
                f"/api/v1/namespaces/{slug_src}/alerts/{alert_id}",
                json={"status": "acknowledged"},
            )
            assert r_al_ack.status_code == 200
            assert r_al_ack.json()["status"] == "acknowledged"

            # 8. Audit filtering
            r_aud = await client.get(
                f"/api/v1/namespaces/{slug_src}/audit",
                params={"q": "sources", "limit": 20},
            )
            assert r_aud.status_code == 200

            # 9. Workspace DELETE
            r_del_src = await client.delete(f"/api/v1/namespaces/{slug_src}")
            assert r_del_src.status_code == 200
            assert r_del_src.json()["deleted"] is True

            r_del_dst = await client.delete(f"/api/v1/namespaces/{slug_dst}")
            assert r_del_dst.status_code == 200
    finally:
        _RUNTIME_LLM_OVERRIDES.clear()
        async with get_session_factory()() as db:
            await db.execute(delete(Namespace).where(Namespace.slug.in_([slug_src, slug_dst])))
            await db.execute(
                delete(SystemSetting).where(
                    SystemSetting.key.in_(["llm_config", "alert_channels", "oidc_group_mappings"])
                )
            )
            await db.commit()
        await dispose_engine()
