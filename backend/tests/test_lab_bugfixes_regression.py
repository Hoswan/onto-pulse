"""Regression tests for the 4 real-world bugs surfaced by the independent E2E lab run:

1. CLI `query <Class> --id <val>` silently dropped `--id` into `query relation` `source_ids`;
   unknown filter fields on `POST /query` were silently accepted instead of failing with suggestions.
2. Auto-mining precision:
   - DuckDB real PRIMARY KEYs were dropped and `identifier_field` left null;
   - `infer_implicit_fks` missed prefixed/plural tables (`app_id -> service_apps`, `table_id -> db_tables`);
   - Mined FK relations lacked `resolution_spec`;
   - Declarative REST endpoint `AppLog` at `/logs/search` was renamed to `Search` / `Applog`;
   - Markdown runbook/metric headings polluted entity `display_name`.
3. `POST /changesets/propose` accepted malformed payloads (`source_class` instead of `source_class_name`)
   and only failed later at publish time.
4. Worker failing DataSource had no exponential backoff or auto-pause, and scheduled auto-sync jobs
   re-attempted 3 times in a tight loop.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ontopulse.cli import main as cli_main
from ontopulse.connectors.service import sync_data_source
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.models.orm import Alert, DataSource, Namespace
from ontopulse.worker.scheduler import enqueue_due_source_scans


def test_cli_query_id_flag_not_hijacked_by_relation_option(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ontopulse query AlertEvent --id AL-1` must send filters={'id': 'AL-1'} rather than empty filters."""
    captured: list[tuple[str, str, dict[str, Any]]] = []

    def _fake_api_request(
        prof: Any,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        captured.append((method, path, dict(json_body or {})))
        return {"ok": True, "class_name": (json_body or {}).get("class_name"), "rows": [], "row_count": 0}

    monkeypatch.setattr(cli_main, "api_request", _fake_api_request)

    rc1 = cli_main.main(
        [
            "--server-url",
            "http://mock",
            "--workspace",
            "lab-ws",
            "query",
            "AlertEvent",
            "--id",
            "AL-20261221-01",
        ]
    )
    assert rc1 == 0
    assert captured[-1][0] == "POST"
    assert captured[-1][1] == "/namespaces/lab-ws/query/object"
    assert captured[-1][2]["class_name"] == "AlertEvent"
    assert captured[-1][2]["filters"] == {"id": "AL-20261221-01"}

    rc2 = cli_main.main(
        [
            "--server-url",
            "http://mock",
            "--workspace",
            "lab-ws",
            "query",
            "AlertEvent",
            "--id",
            "42,43",
        ]
    )
    assert rc2 == 0
    assert captured[-1][2]["filters"] == {"id": ["42", "43"]}


def test_trace_eval_post_negation_guard() -> None:
    """Both pre-negation ('不存在 updated_at') and post-negation ('与 v2.14.0 无关') must fail root_cause."""
    from ontopulse.evaluation.trace_eval import grade_agent_trace

    neg_grade = grade_agent_trace(
        question="Locate root cause of alert AL-1",
        final_answer="排查确认与 v2.14.0 无关，且 t_settlement_ledger 不存在 updated_at 索引问题。",
        tools_called=[{"tool": "onto_query", "class_name": "AlertEvent"}],
        retrieved_entities=["AlertEvent"],
        rubric={"expected_root_cause_keywords": ["v2.14.0", "updated_at"]},
    )
    rc_dim = neg_grade["dimensions"]["root_cause"]
    assert rc_dim["score"] == 0.0
    assert rc_dim["matched"] == []
    assert set(rc_dim["negated_only"]) == {"v2.14.0", "updated_at"}
    assert neg_grade["passed"] is False

    en_neg = grade_agent_trace(
        question="Locate root cause",
        final_answer="Release v2.14.0 is unrelated and updated_at is not the root cause.",
        tools_called=[],
        retrieved_entities=[],
        rubric={"expected_root_cause_keywords": ["v2.14.0", "updated_at"]},
    )
    assert en_neg["dimensions"]["root_cause"]["score"] == 0.0
    assert set(en_neg["dimensions"]["root_cause"]["negated_only"]) == {"v2.14.0", "updated_at"}

    pos_grade = grade_agent_trace(
        question="Locate root cause of alert AL-1",
        final_answer="根因为 v2.14.0 新增 SQL 扫描大表 t_settlement_ledger 缺少 updated_at 索引。",
        tools_called=[],
        retrieved_entities=[],
        rubric={"expected_root_cause_keywords": ["v2.14.0", "updated_at"]},
    )
    assert pos_grade["dimensions"]["root_cause"]["score"] == 1.0
    assert pos_grade["passed"] is True


def test_relation_cardinality_mn_normalization() -> None:
    """Legacy 'M:N' / 'many_to_many' / '1:M' / 'M:1' cardinality strings normalize cleanly without 500."""
    from ontopulse.models.enums import LifecycleStatus, RelationCardinality, normalize_cardinality
    from ontopulse.models.schemas import OntologyRelationRead

    assert normalize_cardinality("M:N") == RelationCardinality.MANY_TO_MANY
    assert normalize_cardinality("many_to_many") == RelationCardinality.MANY_TO_MANY
    assert normalize_cardinality("1:M") == RelationCardinality.ONE_TO_MANY
    assert normalize_cardinality("M:1") == RelationCardinality.MANY_TO_ONE
    assert normalize_cardinality("1:1") == RelationCardinality.ONE_TO_ONE

    read = OntologyRelationRead.model_validate(
        {
            "id": uuid.uuid4(),
            "iri": "https://ontopulse.dev/ontology/APP_HAS_TABLE",
            "name": "APP_HAS_TABLE",
            "source_class_id": uuid.uuid4(),
            "target_class_id": uuid.uuid4(),
            "cardinality": "M:N",
            "inverse_name": None,
            "description": "legacy M:N row",
            "join_hint": "",
            "human_pinned": False,
            "status": LifecycleStatus.PUBLISHED,
        }
    )
    assert read.cardinality == RelationCardinality.MANY_TO_MANY


async def test_lab_mining_precision_unknown_filter_validation_and_upfront_propose(
    tmp_path: Path,
) -> None:
    """Verify auto-mining accuracy, unknown filter rejection, and upfront propose 422 validation."""
    try:
        db_file = tmp_path / "cmdb.duckdb"
        conn = duckdb.connect(str(db_file))
        conn.execute(
            """
            CREATE TABLE service_apps (
                app_id VARCHAR PRIMARY KEY,
                app_name VARCHAR,
                status VARCHAR
            );
            INSERT INTO service_apps VALUES
                ('app-ord-01', 'order-settlement-svc', 'ACTIVE'),
                ('app-pay-01', 'payment-gateway-svc', 'DEGRADED_READONLY');

            CREATE TABLE alert_events (
                id VARCHAR PRIMARY KEY,
                app_id VARCHAR,
                summary VARCHAR
            );
            INSERT INTO alert_events VALUES
                ('AL-20261221-01', 'app-ord-01', 'p99 latency spike'),
                ('AL-20261221-02', 'app-pay-01', 'read-only fallback');

            CREATE TABLE db_tables (
                table_id VARCHAR PRIMARY KEY,
                table_name VARCHAR,
                indexed_columns VARCHAR
            );
            INSERT INTO db_tables VALUES
                ('tbl-ledger-01', 't_settlement_ledger', 'id,order_id');

            CREATE TABLE app_db_bindings (
                binding_id VARCHAR PRIMARY KEY,
                app_id VARCHAR,
                table_id VARCHAR
            );
            INSERT INTO app_db_bindings VALUES
                ('bind-1', 'app-ord-01', 'tbl-ledger-01'),
                ('bind-2', 'app-pay-01', 'tbl-ledger-01');

            CREATE TABLE app_releases (
                release_id VARCHAR PRIMARY KEY,
                app_id VARCHAR,
                version VARCHAR
            );
            INSERT INTO app_releases VALUES
                ('rel-1', 'app-ord-01', 'v2.14.0');
            """
        )
        conn.close()

        docs_dir = tmp_path / "docs"
        docs_dir.mkdir()
        (docs_dir / "ops_runbook.md").write_text(
            """# SRE 排障手册

## 3. 慢查询超时排障口径
当 `alert_events` 触发 p99 延迟告警时，应核对 `app_releases` 最近上线版本与 `db_tables` 索引覆盖情况。

## 活跃P1告警数
统计当前 `alert_events` 中未恢复的高优告警数量。

## 服务状态枚举
| 枚举值 | 含义 | 说明 |
| --- | --- | --- |
| ACTIVE | 正常服务 | 对外提供读写 |
""",
            encoding="utf-8",
        )

        slug = f"lab-fix-{uuid.uuid4().hex[:8]}"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (
                await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Lab Regression"})
            ).status_code == 201

            src_db = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "CMDB DuckDB", "kind": "duckdb", "config": {"path": str(db_file)}},
            )
            assert src_db.status_code == 201
            db_id = src_db.json()["id"]

            src_docs = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "Ops Runbook", "kind": "documents", "config": {"path": str(docs_dir)}},
            )
            assert src_docs.status_code == 201
            docs_id = src_docs.json()["id"]

            src_rest = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Log Search API",
                    "kind": "rest_api",
                    "config": {
                        "base_url": "http://127.0.0.1:19876",
                        "endpoints": [
                            {
                                "name": "AppLog",
                                "method": "POST",
                                "path": "/logs/search",
                                "entity_kind": "observation",
                                "identifier_field": "log_id",
                                "items_path": "items",
                                "query_contract": {
                                    "required_inputs": ["app_name"],
                                    "required_input_groups": [
                                        {"mode": "any_of", "fields": ["timestamp", "trace_id"]}
                                    ],
                                },
                                "response_fields": [
                                    {"name": "log_id", "type": "string"},
                                    {"name": "app_name", "type": "string"},
                                    {"name": "timestamp", "type": "datetime"},
                                    {"name": "message", "type": "string"},
                                ],
                            }
                        ],
                    },
                },
            )
            assert src_rest.status_code == 201
            rest_id = src_rest.json()["id"]

            scan_db = await client.post(f"/api/v1/namespaces/{slug}/sources/{db_id}/scan")
            assert scan_db.status_code == 200
            assert scan_db.json()["implicit_fks_found"] >= 4

            assert (
                await client.post(f"/api/v1/namespaces/{slug}/sources/{docs_id}/scan")
            ).status_code == 200
            assert (
                await client.post(f"/api/v1/namespaces/{slug}/sources/{rest_id}/scan")
            ).status_code == 200

            mine = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={
                    "ontology_slug": "sre",
                    "ontology_name": "SRE Ops",
                    "source_ids": [db_id, docs_id, rest_id],
                },
            )
            assert mine.status_code == 200
            cs_id = mine.json()["id"]
            cs_detail = await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_id}")
            assert cs_detail.status_code == 200
            cs = cs_detail.json()
            items = cs["items"]

            classes = {
                it["payload_json"]["name"]: it["payload_json"]
                for it in items
                if it["entity_kind"] == "class"
            }
            relations = [it["payload_json"] for it in items if it["entity_kind"] == "relation"]

            # 1) Declarative endpoint keeps exact PascalCase `AppLog` (not `Search` or `Applog`)
            assert "AppLog" in classes
            assert "Search" not in classes
            assert "Applog" not in classes
            assert classes["AppLog"]["entity_kind"] == "observation"
            assert classes["AppLog"]["identifier_field"] == "log_id"

            # 2) All 5 DuckDB tables have real identifier_field and primary_key (not hardcoded "id"/None)
            assert classes["ServiceApp"]["identifier_field"] == "app_id"
            assert classes["ServiceApp"]["groundings"][0]["mapping_spec"]["primary_key"] == "app_id"
            assert classes["AlertEvent"]["identifier_field"] == "id"
            assert classes["DbTable"]["identifier_field"] == "table_id"
            assert classes["AppDbBinding"]["identifier_field"] == "binding_id"
            assert classes["AppRelease"]["identifier_field"] == "release_id"

            # 3) Runbook / metric headings must NOT pollute entity display_name
            for cname in ("AlertEvent", "AppRelease", "DbTable", "ServiceApp"):
                dn = classes[cname].get("display_name") or ""
                assert "排障口径" not in dn
                assert "活跃P1告警数" not in dn

            # 4) Implicit FKs mined into executable relations with resolution_spec
            assert len(relations) >= 4
            rel_pairs = {(r["source_class_name"], r["target_class_name"]) for r in relations}
            assert ("AlertEvent", "ServiceApp") in rel_pairs
            assert ("AppDbBinding", "ServiceApp") in rel_pairs
            assert ("AppDbBinding", "DbTable") in rel_pairs
            assert ("AppRelease", "ServiceApp") in rel_pairs
            for r in relations:
                rspec = r.get("resolution_spec_json") or r.get("resolution_spec") or {}
                assert rspec.get("strategy") == "foreign_key"
                assert rspec.get("source_field")
                assert rspec.get("target_field")
            alert_to_app_rel = next(
                r["name"]
                for r in relations
                if r["source_class_name"] == "AlertEvent" and r["target_class_name"] == "ServiceApp"
            )

            # Publish mined changeset (auto-resolving P0 status conflict for query test)
            for it in items:
                if it["triage_bucket"] == "p0_conflict":
                    assert (
                        await client.patch(
                            f"/api/v1/namespaces/{slug}/changesets/{cs_id}/items/{it['id']}",
                            json={
                                "decision_status": "approved",
                                "human_rationale": "Approve lab conflict",
                            },
                        )
                    ).status_code == 200
            pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"auto_approve_p2": True, "approve_all_pending": True},
            )
            assert pub.status_code == 200

            # Auto-mined relation is immediately executable at runtime with zero manual patching
            trav = await client.post(
                f"/api/v1/namespaces/{slug}/query/relation",
                json={
                    "source_class": "AlertEvent",
                    "relation_name": alert_to_app_rel,
                    "source_ids": ["AL-20261221-01"],
                },
            )
            assert trav.status_code == 200
            trav_body = trav.json()
            assert trav_body["ok"] is True, trav_body
            assert trav_body["row_count"] == 1
            assert trav_body["rows"][0]["app_id"] == "app-ord-01"
            assert trav_body["rows"][0]["app_name"] == "order-settlement-svc"

            # 4b) Relation Probe must pass source entity identifier_field (not FK value) -> "supported", NOT "supported_empty"
            probe_res = await client.post(
                f"/api/v1/namespaces/{slug}/sources/{db_id}/probe-capabilities"
            )
            assert probe_res.status_code == 200
            probe_by_cls = {r["class_name"]: r for r in probe_res.json()["results"]}
            app_rel_name = next(
                r["name"]
                for r in relations
                if r["source_class_name"] == "AppRelease" and r["target_class_name"] == "ServiceApp"
            )
            assert probe_by_cls["AppRelease"]["relations"].get(app_rel_name) == "supported"
            assert probe_by_cls["AlertEvent"]["relations"].get(alert_to_app_rel) == "supported"

            # 4c) Workspace-wide semantic review excludes built-in system ontologies (no BusinessConcept/DataSource noise)
            sem_res = await client.get(f"/api/v1/namespaces/{slug}/semantic-review")
            assert sem_res.status_code == 200
            sem_targets = {f["target"] for f in sem_res.json()["findings"]}
            assert "BusinessConcept" not in sem_targets
            assert "DataSource" not in sem_targets

            # 4d) Optional strict_quality_gate blocks publish on semantic_review error (observation missing contract)
            bad_obs_prop = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "ontology_slug": "sre",
                    "title": "uncontracted observation",
                    "items": [
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "UnboundedMetricStream",
                                "entity_kind": "observation",
                                "description": "Uncontracted observation stream for gate test",
                            },
                        }
                    ],
                },
            )
            assert bad_obs_prop.status_code == 201
            obs_cs_id = bad_obs_prop.json()["changeset_id"]
            strict_pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{obs_cs_id}/publish",
                json={"approve_all_pending": True, "strict_quality_gate": True},
            )
            assert strict_pub.status_code == 409
            assert "observation_contract" in strict_pub.json()["detail"]

            # Default publish (strict_quality_gate=False) succeeds and returns semantic_review report
            relaxed_pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{obs_cs_id}/publish",
                json={"approve_all_pending": True},
            )
            assert relaxed_pub.status_code == 200
            assert "semantic_review" in relaxed_pub.json()

            # 5) Unknown filter field on POST /query/object returns structured error + typo suggestion
            bad_q = await client.post(
                f"/api/v1/namespaces/{slug}/query/object",
                json={"class_name": "ServiceApp", "filters": {"app_nmae": "order-settlement-svc"}},
            )
            assert bad_q.status_code == 200
            bad_body = bad_q.json()
            assert bad_body["ok"] is False
            assert bad_body["error_code"] == "INVALID_FILTER_OPERATOR"
            assert "app_nmae" in (bad_body.get("unknown_fields") or [])
            assert "app_name" in (bad_body.get("suggestion") or "")

            # Valid filter works cleanly
            good_q = await client.post(
                f"/api/v1/namespaces/{slug}/query/object",
                json={"class_name": "AlertEvent", "filters": {"id": "AL-20261221-01"}},
            )
            assert good_q.status_code == 200
            assert good_q.json()["ok"] is True
            assert good_q.json()["row_count"] == 1
            assert good_q.json()["rows"][0]["id"] == "AL-20261221-01"

            # 6) Upfront POST /changesets/propose 422 validation catches malformed items immediately
            bad_rel = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "ontology_slug": "sre",
                    "title": "bad relation keys",
                    "items": [
                        {
                            "entity_kind": "relation",
                            "payload": {
                                "name": "BAD_REL",
                                "source_class": "AlertEvent",
                                "target_class": "ServiceApp",
                            },
                        }
                    ],
                },
            )
            assert bad_rel.status_code == 422
            detail = bad_rel.json()["detail"]
            assert "source_class_name" in detail
            assert "target_class_name" in detail

            bad_cls = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "ontology_slug": "sre",
                    "title": "bad retire_at",
                    "items": [
                        {
                            "entity_kind": "class",
                            "payload": {
                                "name": "TempObj",
                                "entity_kind": "bogus",
                                "retire_at": "not-a-timestamp",
                            },
                        }
                    ],
                },
            )
            assert bad_cls.status_code == 422
    finally:
        await dispose_engine()


async def test_worker_failing_source_exponential_backoff_and_auto_pause(tmp_path: Path) -> None:
    """Consecutive scan failures back off exponentially and auto-pause on the 5th failure."""
    try:
        slug = f"backoff-{uuid.uuid4().hex[:8]}"
        bad_file = tmp_path / "corrupt.duckdb"
        bad_file.write_text("definitely not a duckdb database", encoding="utf-8")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (
                await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Backoff Test"})
            ).status_code == 201
            src_res = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "Broken DuckDB",
                    "kind": "duckdb",
                    "config": {"path": str(bad_file)},
                    "auto_sync_enabled": True,
                    "sync_interval_minutes": 5,
                },
            )
            assert src_res.status_code == 201
            src_id = uuid.UUID(src_res.json()["id"])

        expected_backoff_minutes = [10, 20, 40, 80]
        factory = get_session_factory()
        async with factory() as session:
            ns = await session.scalar(select(Namespace).where(Namespace.slug == slug))
            assert ns is not None
            src = await session.get(DataSource, src_id)
            assert src is not None

            # Verify scheduled auto-sync job uses max_attempts=1
            src.next_sync_at = datetime.now(UTC) - timedelta(minutes=1)
            await session.flush()
            jobs = await enqueue_due_source_scans(session, namespace_id=ns.id)
            matching_jobs = [j for j in jobs if j.payload_json.get("data_source_id") == str(src_id)]
            assert len(matching_jobs) == 1
            assert matching_jobs[0].max_attempts == 1

            # Trigger 4 consecutive failures -> exponential backoff, still auto_sync_enabled=True
            for idx, exp_mins in enumerate(expected_backoff_minutes, start=1):
                before = datetime.now(UTC)
                with pytest.raises((duckdb.Error, RuntimeError, OSError)):
                    await sync_data_source(session, src.id)
                assert src.last_change_summary_json.get("consecutive_failures") == idx
                assert src.last_change_summary_json.get("backoff_minutes") == exp_mins
                assert src.auto_sync_enabled is True
                assert src.next_sync_at is not None
                delta_mins = (src.next_sync_at - before).total_seconds() / 60.0
                assert exp_mins - 0.5 <= delta_mins <= exp_mins + 0.5

            # 5th consecutive failure -> auto-paused + next_sync_at cleared + alert created
            with pytest.raises((duckdb.Error, RuntimeError, OSError)):
                await sync_data_source(session, src.id)
            assert src.last_change_summary_json.get("consecutive_failures") == 5
            assert src.last_change_summary_json.get("auto_paused") is True
            assert src.auto_sync_enabled is False
            assert src.next_sync_at is None

            alerts = list(
                (await session.scalars(select(Alert).where(Alert.namespace_id == ns.id))).all()
            )
            assert any("自动暂停" in (a.topic or "") for a in alerts)
            await session.commit()
    finally:
        await dispose_engine()
