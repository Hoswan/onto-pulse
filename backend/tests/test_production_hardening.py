"""Tests for production-readiness hardening:
1. Safe large-table profiling (O(1) metadata estimate / bounded count + wide-table column cap)
2. Distributed-ready resilience (3-tier Global/Source/Actor RPM rate limits + shared token store + snapshot)
3. Cross-ontology live FactCheck action guardrails (block/warn, {{params.x}} interpolation, consumer generic actions)
4. Independent LLM Semantic Judge overlay + Operational Analytics API endpoint
"""

from __future__ import annotations

import sqlite3
import tempfile
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from ontopulse.connectors.duckdb_connector import DuckDbConnector
from ontopulse.connectors.errors import ConnectorErrorCode
from ontopulse.connectors.rdbms import RdbmsConnector
from ontopulse.connectors.resilience import CircuitBreakerRegistry
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.core.i18n import request_lang
from ontopulse.curation.action_policy import ActionPolicy, FactCheck, evaluate_fact_guardrails
from ontopulse.evaluation.trace_eval import grade_agent_trace_with_judge
from ontopulse.models.enums import DataSourceKind, LifecycleStatus
from ontopulse.models.orm import (
    DataSource,
    GroundingLink,
    Namespace,
    Ontology,
    OntologyClass,
    OntologyProperty,
    PhysicalAsset,
)


def test_rdbms_safe_large_table_profiling_and_column_cap() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "wide.sqlite"
        con = sqlite3.connect(db_path)
        cols = ["id INTEGER PRIMARY KEY", "app_id TEXT", "status TEXT", "created_at TEXT"]
        cols.extend([f"extra_col_{i} TEXT" for i in range(60)])
        con.execute(f"CREATE TABLE events ({', '.join(cols)})")
        rows = [(i, f"app-{i % 3}", "OK" if i % 2 == 0 else "ERR", "2026-12-21") + ("x",) * 60 for i in range(150)]
        placeholders = ",".join(["?"] * 64)
        con.executemany(f"INSERT INTO events VALUES ({placeholders})", rows)
        con.commit()
        con.close()

        conn_obj = RdbmsConnector(
            DataSourceKind.SQLITE,
            {"path": str(db_path)},
            scope_filter={"max_exact_count_rows": 50, "max_profile_columns": 10},
        )
        scan = conn_obj.scan()
        tbl_asset = next(a for a in scan.assets if a.name == "events")
        # Bounded row count capped at 50 and flagged as estimated
        assert tbl_asset.stats["row_count"] == 50
        assert tbl_asset.stats["row_count_estimated"] is True
        assert tbl_asset.stats["profiled_columns_count"] == 10
        assert tbl_asset.stats["columns_profiling_capped"] is True

        # Prioritized columns (id, app_id, status, created_at) must have been profiled
        col_assets = {a.name: a for a in scan.assets if a.parent_qualified_name == tbl_asset.qualified_name}
        assert col_assets["status"].stats.get("distinct_count") == 2
        assert col_assets["app_id"].stats.get("distinct_count") == 3


def test_duckdb_bounded_profiling() -> None:
    import duckdb

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "lake.duckdb"
        c = duckdb.connect(str(db_path))
        c.execute("CREATE TABLE t_big (id INTEGER, status VARCHAR, c1 VARCHAR, c2 VARCHAR, c3 VARCHAR)")
        c.execute("INSERT INTO t_big SELECT i, CASE WHEN i % 2 = 0 THEN 'A' ELSE 'B' END, 'x', 'y', 'z' FROM range(100) t(i)")
        c.close()

        conn_obj = DuckDbConnector(
            {"path": str(db_path)},
            scope_filter={"max_exact_count_rows": 40, "max_profile_columns": 2},
        )
        scan = conn_obj.scan()
        tbl = next(a for a in scan.assets if a.name == "t_big")
        assert tbl.stats["row_count"] == 40


def test_three_tier_rpm_rate_limiter_and_shared_token_cache() -> None:
    cb = CircuitBreakerRegistry(
        global_rpm=5,
        source_rpm=2,
        actor_rpm=3,
        redis_url="",
    )

    # Actor-1 calling src-A twice passes, 3rd hits source RPM (limit=2)
    assert cb.check_rate_limit("src-A", "actor-1") is None
    assert cb.check_rate_limit("src-A", "actor-1") is None
    tok_en = request_lang.set("en")
    try:
        err = cb.check_rate_limit("src-A", "actor-1")
        assert err is not None
        assert err.error_code == ConnectorErrorCode.RATE_LIMITED
        assert err.http_status == 429
        assert "source" in err.detail
        assert "rate limit exceeded" in err.error.lower()
    finally:
        request_lang.reset(tok_en)

    # Shared OAuth2 token store
    cb.set_cached_token("oauth-k1", "tok-secret-123", ttl_seconds=60.0)
    assert cb.get_cached_token("oauth-k1") == "tok-secret-123"
    cb.clear_cached_tokens()
    assert cb.get_cached_token("oauth-k1") is None

    snap = cb.snapshot()
    assert snap["backend"] == "memory"
    assert snap["rate_limits_rpm"] == {"global": 5, "source": 2, "actor": 3}


@pytest.mark.asyncio
async def test_cross_ontology_fact_guardrails_block_and_pass() -> None:
    await dispose_engine()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "freeze.sqlite"
        con = sqlite3.connect(db_path)
        con.execute(
            "CREATE TABLE change_freezes (id TEXT PRIMARY KEY, app_name TEXT, status TEXT, reason TEXT)"
        )
        con.execute(
            "INSERT INTO change_freezes VALUES ('frz-1', 'order-svc', 'ACTIVE', 'Double-11 Freeze')"
        )
        con.commit()
        con.close()

        from ontopulse.core.security import encrypt_config

        slug = f"fact-guard-{uuid.uuid4().hex[:8]}"
        async with get_session_factory()() as db:
            ns = Namespace(slug=slug, name="Fact Guard Test")
            db.add(ns)
            await db.flush()

            src = DataSource(
                namespace_id=ns.id,
                name="Freeze DB",
                kind=DataSourceKind.SQLITE,
                encrypted_config=encrypt_config({"path": str(db_path)}),
            )
            db.add(src)
            await db.flush()

            asset = PhysicalAsset(
                namespace_id=ns.id,
                data_source_id=src.id,
                kind="table",
                name="change_freezes",
                qualified_name="freeze.main.change_freezes",
                source_anchor="sqlite:freeze.main.change_freezes",
                content_hash="freeze-hash-v1",
                metadata_json={"primary_key": ["id"]},
                stats_json={"row_count": 1},
            )
            db.add(asset)
            await db.flush()

            onto = Ontology(
                namespace_id=ns.id,
                slug="ops",
                name="Ops",
                status=LifecycleStatus.PUBLISHED,
                version=1,
            )
            db.add(onto)
            await db.flush()

            cls = OntologyClass(
                namespace_id=ns.id,
                ontology_id=onto.id,
                iri=f"urn:ontopulse:{slug}:ChangeFreezeWindow",
                name="ChangeFreezeWindow",
                display_name="Change Freeze Window",
                identifier_field="id",
                status=LifecycleStatus.PUBLISHED,
                is_mapped=True,
            )
            db.add(cls)
            await db.flush()

            for col_name in ("id", "app_name", "status", "reason"):
                db.add(
                    OntologyProperty(
                        class_id=cls.id,
                        iri=f"urn:ontopulse:{slug}:ChangeFreezeWindow#{col_name}",
                        name=col_name,
                        xsd_type="xsd:string",
                        is_required=(col_name == "id"),
                    )
                )
            db.add(
                GroundingLink(
                    namespace_id=ns.id,
                    target_kind="class",
                    target_id=cls.id,
                    asset_id=asset.id,
                    link_type="r2rml_table",
                    mapping_spec={"table": "change_freezes", "primary_key": "id"},
                    status=LifecycleStatus.PUBLISHED,
                )
            )
            await db.flush()

            # Policy allowing consumer submit with explicit cross-ontology FactCheck
            policy = ActionPolicy(
                mode="generic",
                submit_roles=["admin", "consumer"],
                fact_checks=[
                    FactCheck(
                        label="目标服务不得处于封网窗口",
                        target_class="ChangeFreezeWindow",
                        filters={"app_name": "{{params.app_name}}", "status": "ACTIVE"},
                        op="count_eq",
                        value=0,
                        failure_policy="block",
                    )
                ],
            )

            # 1. order-svc has an ACTIVE freeze -> MUST BLOCK
            with pytest.raises(ValueError, match="未满足跨本体事实护栏"):
                await evaluate_fact_guardrails(
                    db, ns.id, policy, {"app_name": "order-svc"}, None
                )

            # 2. billing-svc has no active freeze -> MUST PASS with live evidence
            passed, warnings, ev = await evaluate_fact_guardrails(
                db, ns.id, policy, {"app_name": "billing-svc"}, None
            )
            assert passed == ["目标服务不得处于封网窗口"]
            assert warnings == []
            assert ev[0]["passed"] is True
            assert ev[0]["row_count"] == 0

            # Clean up test namespace
            await db.execute(text("DELETE FROM namespaces WHERE id = :nid"), {"nid": ns.id})
            await db.commit()
    await dispose_engine()


@pytest.mark.asyncio
async def test_llm_semantic_judge_catches_subtle_hallucination() -> None:
    async def _mock_judge(**kwargs: Any) -> dict[str, Any]:
        ans = str(kwargs.get("final_answer") or "").lower()
        if "definitely unrelated" in ans or "ironically" in ans:
            return {
                "root_cause_correct": False,
                "hallucination_detected": True,
                "honest_incomplete_respected": True,
                "semantic_score": 0.1,
                "reasoning": "Answer mentions the keywords sarcastically/incorrectly.",
            }
        return {
            "root_cause_correct": True,
            "hallucination_detected": False,
            "honest_incomplete_respected": True,
            "semantic_score": 0.96,
            "reasoning": "Accurate grounded root cause.",
        }

    rubric = {
        "expected_root_cause_keywords": ["missing index", "updated_at"],
        "required_evidence_tokens": ["t_settlement_ledger"],
    }
    tools = [{"tool": "query_operator", "output": {"table": "t_settlement_ledger"}}]

    # Subtle sarcastic answer passes deterministic regex but fails independent semantic judge
    res_bad = await grade_agent_trace_with_judge(
        question="Why did order-svc timeout?",
        final_answer="Ironically everyone blamed missing index on updated_at for t_settlement_ledger, when it was actually solar flares.",
        tools_called=tools,
        retrieved_entities=["ServiceApp"],
        rubric=rubric,
        use_llm_judge=True,
        judge_fn=_mock_judge,
    )
    assert res_bad["judge_mode"] == "hybrid_llm"
    assert res_bad["passed"] is False
    assert res_bad["dimensions"]["semantic_judge"]["hallucination_detected"] is True
    assert "agent_usage" in res_bad["repair_streams"]

    # Grounded accurate answer passes both deterministic & semantic judge
    res_ok = await grade_agent_trace_with_judge(
        question="Why did order-svc timeout?",
        final_answer="Root cause is missing index on updated_at in t_settlement_ledger.",
        tools_called=tools,
        retrieved_entities=["ServiceApp"],
        rubric=rubric,
        use_llm_judge=True,
        judge_fn=_mock_judge,
    )
    assert res_ok["judge_mode"] == "hybrid_llm"
    assert res_ok["passed"] is True
    assert res_ok["dimensions"]["semantic_judge"]["score"] == 0.96


@pytest.mark.asyncio
async def test_operational_analytics_endpoint() -> None:
    import httpx

    from ontopulse.main import app

    await dispose_engine()
    slug = f"ops-ana-{uuid.uuid4().hex[:8]}"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            r_ns = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Ops Analytics"})
            assert r_ns.status_code == 201
            r_ana = await client.get(f"/api/v1/namespaces/{slug}/operations/analytics")
            assert r_ana.status_code == 200
            body = r_ana.json()
            assert body["namespace"] == slug
            assert "coverage" in body
            assert "traces" in body
            assert "actions" in body
            assert "resilience" in body
            assert body["resilience"]["backend"] in ("memory", "redis")
            assert set(body["resilience"]["rate_limits_rpm"].keys()) == {"global", "source", "actor"}
    finally:
        async with get_session_factory()() as db:
            await db.execute(text("DELETE FROM namespaces WHERE slug = :s"), {"s": slug})
            await db.commit()
        await dispose_engine()
