"""Regression tests for delegated decisions and the uncertain external-write boundary."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.curation.action_policy import ActionPolicy, project
from ontopulse.main import app
from ontopulse.models.orm import ActionRequest, ExecutionRecipe


def test_policy_requires_explicit_scope_and_distinct_review_authority():
    with pytest.raises(ValidationError):
        ActionPolicy.model_validate({"submit_roles": ["consumer"]})
    with pytest.raises(ValidationError):
        ActionPolicy.model_validate({"review_roles": ["data_engineer"]})
    with pytest.raises(ValidationError):
        ActionPolicy.model_validate({"recipe": "plan", "bindings": {"total": "amount"}})
    gid = uuid.uuid4()
    with pytest.raises(ValidationError):
        ActionPolicy(submit_grants=[gid], review_grants=[gid])
    assert not ActionPolicy().allows(SimpleNamespace(role="consumer"))


def test_decision_projection_is_minimal_and_checks_every_row():
    p = ActionPolicy.model_validate(
        {
            "recipe": "plan",
            "bindings": {"lines": "items", "total": "amount"},
            "conditions": [
                {
                    "label": "限额",
                    "scope": "summary",
                    "field": "amount",
                    "op": "lte",
                    "value": "2.30",
                },
                {"label": "批次", "scope": "each", "field": "batch", "op": "in", "value": ["B"]},
            ],
        }
    )
    recipe = ExecutionRecipe(
        name="plan", summary="one batch", steps_json=[{"key": "oid", "field": "cost"}]
    )
    rows = [
        {"oid": 2, "cost": "1.20", "batch": "B", "private": "hidden"},
        {"oid": 1, "cost": "1.10", "batch": "B"},
    ]
    result = {"ok": True, "details": rows, "data": [{"ids": [1, 2], "amount": "2.30", "count": 2}]}
    args, proof = project(p, recipe, result)
    assert args == {
        "lines": [{"id": 1, "amount": "1.10"}, {"id": 2, "amount": "1.20"}],
        "total": "2.30",
    }
    assert "hidden" not in str(proof)
    assert project(p, recipe, {**result, "details": rows[::-1]}) == (args, proof)
    with pytest.raises(ValueError, match="批次"):
        project(p, recipe, {**result, "details": [rows[0], {"oid": 1, "cost": "1.10"}]})
    with pytest.raises(ValueError, match="重复"):
        project(p, recipe, {**result, "details": [*rows, rows[0]]})
    with pytest.raises(ValueError, match="完整"):
        project(p, recipe, {**result, "incomplete": True})


async def test_expired_revoked_and_unconfirmed_actions_do_not_retry(monkeypatch):
    token = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "admin_token", token)
    ns = "receipt-" + token[:8]
    root = f"/api/v1/namespaces/{ns}"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Admin-Token": token},
        ) as c:

            async def post(route, **body):
                r = await c.post(root + route, json=body)
                assert r.is_success, r.text
                return r.json()

            assert (await c.post("/api/v1/namespaces", json={"slug": ns, "name": ns})).is_success
            src = await post(
                "/sources",
                name="finance",
                kind="rest_api",
                config={"base_url": "https://finance.invalid"},
            )
            req = await post(
                "/actions",
                name="submit",
                data_source_id=src["id"],
                binding_spec={"path": "/pay"},
                policy={
                    "receipt_field": "receipt",
                    "submit_roles": ["admin"],
                    "review_roles": ["steward"],
                },
            )
            changeset = "/changesets/" + req["changeset_id"]
            trial = await post(changeset + "/preview")
            await post(changeset + "/publish", digest=trial["digest"], approve_all_pending=True)

            async def approved(name):
                user = await post("/grants", role="steward", name=name)
                dry = await post(
                    "/exec/action", action_name="submit", dry_run=True, params={"n": 1}
                )
                uid = dry["request_id"]
                review = await c.post(
                    root + "/action-requests/" + uid + "/approve",
                    headers={"X-Grant-Key": user["api_key"]},
                )
                assert review.json()["state"] == "approved"
                return uid, user

            calls = []

            def probe(action, payload):
                calls.append(payload["idempotency_key"])
                return SimpleNamespace(ok=True, data={"status": "pending"}, summary="accepted")

            monkeypatch.setattr(
                "ontopulse.retrieval.resolver.build_connector",
                lambda *_: SimpleNamespace(probe=probe),
            )
            uid, revoked = await approved("revoked")
            assert (await c.delete(root + "/grants/" + revoked["id"])).is_success
            assert not (await post("/exec/action", action_name="submit", request_id=uid))["ok"]
            old, _ = await approved("expired")
            async with get_session_factory()() as db:
                row = await db.get(ActionRequest, uuid.UUID(old))
                assert row
                row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
                await db.commit()
            assert not (await post("/exec/action", action_name="submit", request_id=old))["ok"]
            assert not calls
            fresh, _ = await approved("current")
            res = await post("/exec/action", action_name="submit", request_id=fresh)
            assert not res["ok"] and res["state"] == "uncertain"
            assert not (await post("/exec/action", action_name="submit", request_id=fresh))["ok"]
            assert calls == [fresh]
            log = (await c.get(root + "/action-history")).json()
            assert {r["id"]: r["state"] for r in log} == {
                uid: "invalidated",
                old: "expired",
                fresh: "uncertain",
            }
    finally:
        await dispose_engine()
