"""Tests for Evaluation Datasets (suites, PATCH, CSV/JSONL batch import, batch actions, single-case run)."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import delete

from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.models.orm import Namespace


@pytest.mark.asyncio
async def test_eval_dataset_crud_import_batch_and_single_run() -> None:
    slug = f"eval-ds-{uuid.uuid4().hex[:8]}"
    await dispose_engine()

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=30.0,
        ) as client:
            r = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Eval Dataset Test"})
            assert r.status_code == 201, r.text

            # 1. Create a qa_assertion with auto-generated name & custom suite/tags
            r_add = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios",
                json={
                    "suite": "finance_kpi",
                    "eval_kind": "qa_assertion",
                    "tags": ["P0", "财务"],
                    "question": "当前有效净营收是多少？",
                    "assertions": [{"type": "contains", "value": "GMV"}],
                },
            )
            assert r_add.status_code == 201, r_add.text
            sc1 = r_add.json()
            assert sc1["suite"] == "finance_kpi"
            assert sc1["eval_kind"] == "qa_assertion"
            assert sc1["tags"] == ["P0", "财务"]
            assert sc1["name"].startswith("case_")
            assert sc1["is_active"] is True

            # 2. Batch import CSV (with Chinese headers + multi-turn rubric row)
            csv_body = (
                "标识,评测集,类型,问题,期望结果,标签,根因关键词\n"
                "csv_mrr_01,finance_kpi,问答断言,本月 MRR 是多少？,MRR,月报,\n"
                "csv_rca_01,sre_rca,多跳排障,告警 AL-01 的根因是什么？,,P0;慢查询,missing_index;v2.14.0\n"
            )
            r_imp = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/batch-import",
                json={"format": "csv", "content": csv_body, "on_conflict": "skip"},
            )
            assert r_imp.status_code == 201, r_imp.text
            imp_data = r_imp.json()
            assert imp_data["created_count"] == 2
            assert imp_data["error_count"] == 0

            # Re-import same CSV with skip -> 0 created, 2 skipped
            r_imp_skip = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/batch-import",
                json={"format": "csv", "content": csv_body, "on_conflict": "skip"},
            )
            assert r_imp_skip.status_code == 201
            assert r_imp_skip.json()["skipped_count"] == 2

            # Re-import JSONL with overwrite -> updates existing row
            jsonl_body = json.dumps(
                {
                    "name": "csv_mrr_01",
                    "suite": "finance_kpi",
                    "question": "本月净 MRR 是多少？（更新后）",
                    "expected": "MRR",
                    "tags": ["月报", "已校准"],
                },
                ensure_ascii=False,
            )
            r_imp_ov = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/batch-import",
                json={"format": "jsonl", "content": jsonl_body, "on_conflict": "overwrite"},
            )
            assert r_imp_ov.status_code == 201, r_imp_ov.text
            assert r_imp_ov.json()["updated_count"] == 1

            # 3. Filter listing by suite & eval_kind
            r_fin = await client.get(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios",
                params={"suite": "finance_kpi", "include_inactive": "true"},
            )
            assert r_fin.status_code == 200
            fin_items = r_fin.json()
            assert len(fin_items) == 2
            mrr_row = next(x for x in fin_items if x["name"] == "csv_mrr_01")
            assert "更新后" in mrr_row["question"]

            r_rca = await client.get(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios",
                params={"eval_kind": "trace_rubric", "include_inactive": "true"},
            )
            assert r_rca.status_code == 200
            rca_items = r_rca.json()
            assert len(rca_items) == 1
            rca_id = rca_items[0]["id"]
            assert rca_items[0]["rubric"]["expected_root_causes"] == ["missing_index", "v2.14.0"]

            # 4. PATCH scenario (edit + toggle inactive)
            r_patch = await client.patch(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/{sc1['id']}",
                json={"is_active": False, "suite": "release_gate", "eval_kind": "release_gate"},
            )
            assert r_patch.status_code == 200, r_patch.text
            assert r_patch.json()["is_active"] is False
            assert r_patch.json()["suite"] == "release_gate"

            # Default list excludes inactive; include_inactive=true includes it
            r_active = await client.get(f"/api/v1/namespaces/{slug}/evaluations/scenarios")
            assert len(r_active.json()) == 2
            r_all = await client.get(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios",
                params={"include_inactive": "true"},
            )
            assert len(r_all.json()) == 3

            # 5. Batch action: re-enable + move_suite
            r_ba = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/batch-action",
                json={
                    "scenario_ids": [sc1["id"]],
                    "action": "enable",
                },
            )
            assert r_ba.status_code == 200
            assert r_ba.json()["affected"] == 1

            # 6. Single-case run on trace_rubric returns clean skipped verdict without crashing
            r_single_rca = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/{rca_id}/run"
            )
            assert r_single_rca.status_code == 200, r_single_rca.text
            assert r_single_rca.json()["skipped"] is True

            # 7. Suite-filtered EvalRun excludes trace_rubric cases automatically
            r_run_rca = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/runs",
                json={"suite": "sre_rca"},
            )
            assert r_run_rca.status_code == 201, r_run_rca.text
            assert r_run_rca.json()["total_scenarios"] == 0

            # 8. Batch delete cleanup
            r_del = await client.post(
                f"/api/v1/namespaces/{slug}/evaluations/scenarios/batch-action",
                json={"scenario_ids": [sc1["id"], rca_id], "action": "delete"},
            )
            assert r_del.status_code == 200
            assert r_del.json()["affected"] == 2
    finally:
        async with get_session_factory()() as db:
            await db.execute(delete(Namespace).where(Namespace.slug == slug))
            await db.commit()
        await dispose_engine()
