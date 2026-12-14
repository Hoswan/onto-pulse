"""Regression tests for business correctness, task identity and worker recovery."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from ontopulse.cli.daemon import _task_result
from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.core.privacy import clean_record, retained_stats
from ontopulse.evaluation.evaluator import _evaluate_assertion
from ontopulse.main import app
from ontopulse.models.enums import JobType
from ontopulse.models.orm import AgentTask, DocumentChunk, PhysicalAsset
from ontopulse.retrieval.plans import aggregate, validate_graph
from ontopulse.retrieval.sql_firewall import validate_sql_firewall
from ontopulse.worker.queue import claim_next_job, enqueue_job


def test_set_plan_counts_once_and_validates_types():
    outputs = {
        "a": [{"order": 1, "amount": 100}, {"order": 1, "amount": 100}, {"order": 2, "amount": 50}],
        "b": [{"except": [2]}],
    }
    join = {"kind": "anti_join", "input": "a", "key": "order", "right": "b", "right_key": "except"}
    outputs["kept"] = aggregate(join, outputs)
    total = {"kind": "summarize", "input": "kept", "key": "order", "field": "amount"}
    assert aggregate(total, outputs) == [dict(ids=[1], count=1, amount=100)]
    outputs["kept"][1]["amount"] = 300
    with pytest.raises(ValueError):
        aggregate(total, outputs)
    with pytest.raises(ValueError):
        aggregate(join, dict(outputs, b=[{"except": ["2"]}]))
    with pytest.raises(KeyError):
        aggregate(join, dict(outputs, b=[{}]))


def test_no_disconnected_or_unsupported_steps():
    with pytest.raises(ValueError):
        validate_graph([{"kind": "object_query"}, {"kind": "object_query"}])
    with pytest.raises(ValueError):
        validate_graph([{"kind": "unknown"}])
    with pytest.raises(ValueError):
        validate_graph([{"kind": "summarize", "input": "unknown"}])


def test_numeric_and_set_assertions_reject_partial_and_duplicates():
    assertion = {"type": "ids_equal", "field": "id", "value": [1, 2]}
    assert _evaluate_assertion(assertion, {"data": [{"id": 2}, {"id": 1}]})[0]
    assert not _evaluate_assertion(assertion, {"data": [{"id": [1, 2, 2]}]})[0]
    assert not _evaluate_assertion(assertion, {"data": [{"id": [1, 2]}], "has_more": True})[0]
    assert not _evaluate_assertion(
        {"type": "value_equals", "field": "price", "value": 10}, {"data": [{"price": 100}]}
    )[0]


def test_minimal_profile_and_structured_result_contract():
    stats = {"sample_size": 4, "top_values": ["x"], "min": 10}
    assert retained_stats("owner_email", stats, {}) == {"sample_size": 4}
    assert retained_stats("status", stats, {"profile_values": "none"}) == {"sample_size": 4}
    assert retained_stats("price", stats, {}) == {"sample_size": 4}
    assert clean_record({"items": [{"phone": "x", "id": 1}]}, set()) == {"items": [{"id": 1}]}
    assert _task_result(f"changeset_id={uuid.uuid4()}") == {}
    assert _task_result('{"no_changes": true, "summary":"reviewed"}')["no_changes"]


def test_union_has_a_bound():
    verdict = validate_sql_firewall("SELECT 1 UNION ALL SELECT 2", max_rows=1)
    assert verdict.allowed and "LIMIT 1" in verdict.sanitized_sql


async def test_auth_expiry_cancel_and_job_reclaim(monkeypatch):
    token = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "admin_token", token)
    admin = {"X-Admin-Token": token}
    slug = "test-" + uuid.uuid4().hex[:10]
    base = "/api/v1/namespaces/" + slug
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            ns = (
                await c.post(
                    "/api/v1/namespaces", json={"slug": slug, "name": "test"}, headers=admin
                )
            ).json()
            key = (
                await c.post(
                    base + "/grants", json={"name": "worker", "role": "runtime"}, headers=admin
                )
            ).json()["api_key"]
            runtime = {"X-Grant-Key": key}
            assert (await c.get(base + "/sources", headers=runtime)).status_code == 403
            rt = (
                await c.post(
                    base + "/runtimes/register",
                    headers=runtime,
                    json={
                        "machine_id": "local",
                        "hostname": "dev",
                        "provider": "codex",
                        "cli_command": "codex",
                    },
                )
            ).json()
            task = (
                await c.post(
                    base + "/tasks",
                    headers=admin,
                    json={"task_type": "mine_ontology", "runtime_id": rt["id"]},
                )
            ).json()

            async def claim():
                return (
                    await c.post(
                        base + "/tasks/claim", headers=runtime, json={"runtime_id": rt["id"]}
                    )
                ).json()

            first = await claim()
            bearer = {"Authorization": "Bearer " + first["task_token"]}
            assert (await c.get(base + "/sources", headers=bearer)).status_code == 200
            async with get_session_factory()() as session:
                entity = await session.get(AgentTask, uuid.UUID(task["id"]))
                entity.token_expires_at = datetime.now(UTC) - timedelta(seconds=1)
                await session.commit()
            assert (await c.get(base + "/sources", headers=bearer)).status_code == 401
            second = await claim()
            assert (
                second["task_token"] != first["task_token"] and second["task"]["id"] == task["id"]
            )
            assert (
                await c.post(base + "/tasks/" + task["id"] + "/cancel", headers=admin)
            ).status_code == 200
            assert (
                await c.get(
                    base + "/sources", headers={"Authorization": "Bearer " + second["task_token"]}
                )
            ).status_code == 401
            async with get_session_factory()() as session:
                job = await enqueue_job(session, uuid.UUID(ns["id"]), JobType.SOURCE_SCAN, {})
                assert await claim_next_job(session, "one", job.id)
                assert not await claim_next_job(session, "two", job.id)
                job.locked_at = datetime.now(UTC) - timedelta(hours=1)
                await session.flush()
                assert await claim_next_job(session, "two", job.id)
                assert job.attempts == 2 and job.locked_by == "two"
                await session.rollback()
            assert (await c.get(base + "/jobs/summary", headers=admin)).json()[
                "running_over_15min"
            ] == 0
    finally:
        await dispose_engine()


async def test_metadata_only_and_ambiguous_sources(tmp_path: Path):
    slug = "minimal-" + uuid.uuid4().hex[:10]
    base = "/api/v1/namespaces/" + slug
    (tmp_path / "brief.md").write_text("# Test\nNEVER_STORE_SENTINEL")
    (tmp_path / "facts.csv").write_text("id,amount\n1,100\n")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            ns = (await c.post("/api/v1/namespaces", json={"slug": slug, "name": "test"})).json()
            for name, kind in [("docs", "documents"), ("a", "duckdb"), ("b", "duckdb")]:
                src = (
                    await c.post(
                        base + "/sources",
                        json={
                            "name": name,
                            "kind": kind,
                            "config": {"path": str(tmp_path)},
                            "scope_filter": {"index_content": False, "profile_values": "none"},
                        },
                    )
                ).json()
                assert (await c.post(base + "/sources/" + src["id"] + "/scan")).status_code == 200
                assets = (await c.get(base + "/sources/" + src["id"] + "/assets")).text
                assert "NEVER_STORE_SENTINEL" not in assets
            async with get_session_factory()() as session:
                assert not await session.scalar(
                    select(func.count())
                    .select_from(DocumentChunk)
                    .join(PhysicalAsset, PhysicalAsset.id == DocumentChunk.asset_id)
                    .where(PhysicalAsset.namespace_id == uuid.UUID(ns["id"]))
                )
            result = (
                await c.post(base + "/retrieve/sql", json={"sql": "SELECT SUM(amount) FROM facts"})
            ).json()
            assert result["incomplete"] and not result["ok"]
    finally:
        await dispose_engine()
