"""Public contract for automated follow-up and independently authorized settlement."""

import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from ontopulse.curation.action_policy import ActionPolicy
from ontopulse.retrieval.intent import outcome_intent, plan_match


@pytest.mark.parametrize(
    "question,lot",
    [
        ("这次冷链召回应该赔哪些运单、分别多少钱、为什么、合计多少？", None),
        ("仅 B 批的冷链召回应赔哪些运单？", "B"),
        ("冷链召回应赔哪些运单？仅限批次B。", "B"),
        ("B批次冷链召回应赔哪些运单？", "B"),
    ],
)
def test_scope_is_preserved(question, lot):
    plan = SimpleNamespace(name="example", question_patterns=["冷链召回应赔哪些运单？"])
    score, params = plan_match(plan, question, None)
    assert score and params == ({"lot": lot} if lot else {})
    assert not plan_match(plan, "未签收的冷链召回应赔哪些运单？", None)[0]
    assert outcome_intent("冷链召回已赔付多少？")[1] == "completed"


def test_risk_bands_are_disjoint_and_require_pinned_principals():
    first, second, buyer = [uuid.uuid4() for _ in range(3)]
    policy = dict(
        recipe="ship",
        bindings={"ids": "ids"},
        submit_grants=[buyer],
        review_grants=[first],
        second_review_grants=[second],
        second_review_above="2500",
        auto_approve_up_to="1000",
        once_per_object=True,
        receipt_field="code",
    )
    for changes in (
        dict(second_review_grants=[first]),
        dict(auto_approve_up_to=2600),
        dict(receipt_field=""),
        dict(submit_grants=[]),
        dict(once_per_object=False),
        dict(receipt_path="https://other.invalid"),
    ):
        with pytest.raises(ValidationError):
            ActionPolicy.model_validate({**policy, **changes})
    tiers = ActionPolicy.model_validate(policy)
    for amount, expected in [("0", 1), ("1000", 0), ("1000.01", 1), (2500, 1), ("2500.01", 2)]:
        assert (
            tiers.levels({"summary": {"amount": amount}, "items": [{"amount": amount}]}) == expected
        )
    assert tiers.levels({"summary": {"amount": 1}, "items": [{"amount": 2}, {"amount": -1}]}) == 1


@pytest.mark.parametrize("resolution", ["confirmed", "manual", "not_executed"])
async def test_delegated_mcp_through_receipt_resolution(monkeypatch, resolution):
    import httpx

    from ontopulse.core.config import get_settings
    from ontopulse.core.database import dispose_engine
    from ontopulse.main import app

    key = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "admin_token", key)
    slug = "mcp-" + key[:8]
    base = f"/api/v1/namespaces/{slug}"
    calls = []
    params = {"value": 5}
    response = {}

    def probe(verb, body):
        if verb == "call_request":
            calls.append(body["idempotency_key"])
            return SimpleNamespace(ok=True, data={"ok": True}, summary="incomplete")
        assert verb == "call_get" and body["path"] == "/receipt/" + calls[-1]
        return SimpleNamespace(ok=True, data=response)

    monkeypatch.setattr(
        "ontopulse.retrieval.resolver.build_connector", lambda *_: SimpleNamespace(probe=probe)
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:

            async def admin(path, **body):
                r = await c.post(
                    base + path if path else "/api/v1/namespaces",
                    headers={"X-Admin-Token": key},
                    json=body,
                )
                assert r.is_success, r.text
                return r.json()

            await admin("", slug=slug, name=slug)
            user = await admin("/grants", name="Applicant", role="data_engineer", mcp_actions=True)
            approver = await admin("/grants", name="Reviewer", role="steward", mcp_actions=True)
            restricted = await admin("/grants", name="Read only MCP", role="steward")
            src = await admin(
                "/sources",
                name="Ledger",
                kind="rest_api",
                config={"base_url": "https://lab.invalid"},
            )
            cs = await admin(
                "/actions",
                name="notify",
                data_source_id=src["id"],
                binding_spec={"path": "/send"},
                policy={
                    "receipt_field": "ref",
                    "receipt_path": "/receipt/{request_id}",
                    "review_grants": [approver["id"]],
                },
            )
            path = "/changesets/" + cs["changeset_id"]
            trial = await admin(path + "/preview")
            await admin(path + "/publish", approve_all_pending=True, digest=trial["digest"])

            async def mcp(who, tool="onto_action_request", **args):
                r = await c.post(
                    base + "/mcp",
                    headers={"X-Grant-Key": who["api_key"]},
                    json={"method": "tools/call", "params": {"name": tool, "arguments": args}},
                )
                assert r.status_code == 200
                result = r.json()
                if "error" in result:
                    return result["error"]
                return result["result"]["structuredContent"]

            async def run(**kw):
                return await mcp(user, "onto_exec_action", action_name="notify", **kw)

            assert (await mcp(restricted, operation="inbox"))["code"] == -32003
            assert (await run(dry_run=True, params=params))["state"] == "preview"
            assert not (await mcp(user, operation="mine"))["requests"]
            assert not (await run(dry_run=True, submit=True, params=params))["ok"]
            rejected = (await run(submit=True, params=params))["request_id"]
            assert (
                await mcp(
                    approver, operation="reject", request_id=rejected, note="needs correction"
                )
            )["state"] == "rejected"
            assert not (await run(request_id=rejected))["ok"]
            uid = (await run(submit=True, params=params))["request_id"]
            assert (await mcp(approver, operation="inbox"))["requests"][0]["id"] == uid
            assert (await mcp(user, operation="approve", request_id=uid, note="self"))[
                "code"
            ] == -32003
            assert (await mcp(approver, operation="approve", request_id=uid, note="checked"))["ok"]
            assert (await run(request_id=uid))["state"] == "uncertain"
            assert (await mcp(user, operation="status", request_id=uid))["own"]
            assert (await mcp(user, operation="reconcile", request_id=uid))["code"] == -32003

            async def settle(**kw):
                return await mcp(approver, operation="reconcile", request_id=uid, **kw)

            response.update(request_id=uid, status="confirmed", ref="L-1", params={"value": 6})
            assert not (await settle())["ok"]
            if resolution == "manual":
                assert (await settle(receipt="M-1"))["code"] == -32602
                final = await settle(receipt="M-1", note="checked external ledger")
            else:
                response.update(params=params)
                if resolution == "not_executed":
                    response.update(status="not_executed", ref=None)
                    assert not (await settle())["ok"]
                    response.update(final=True)
                final = await settle()
            assert final["state"] == (
                "not_executed" if resolution == "not_executed" else "succeeded"
            )
            assert (await settle())["code"] == -32602
            assert not (await run(request_id=uid))["ok"] and calls == [uid]
            audit = await mcp(approver, request_id=uid, operation="audit")
            assert audit["request"]["state"] == final["state"]
            assert any(event["detail"]["stage"] == "reconcile" for event in audit["events"])
    finally:
        await dispose_engine()


@pytest.mark.parametrize(
    "query,bucket",
    [
        ("这次冷链召回已经赔了多少钱？", "completed"),
        ("这次冷链召回已经赔付了多少钱？", "completed"),
        ("这次冷链召回还有多少钱没赔？", "outstanding"),
        ("冷链召回还有多少没赔？", "outstanding"),
        ("这次冷链召回还有多少尚未赔付？", "outstanding"),
        ("冷链召回尚未赔多少钱？", "outstanding"),
        ("这次冷链召回待核实的金额是多少？", "uncertain"),
        ("这次冷链召回待核实多少钱？", "uncertain"),
        ("这次冷链召回还有多少钱待核实？", "uncertain"),
        ("这次冷链召回有多少赔付待核实？", "uncertain"),
        ("冷链召回待核实的赔付有多少？", "uncertain"),
        ("冷链召回还有多少钱尚未发送？", "outstanding"),
    ],
)
def test_outcome_questions_bind_to_read_only_projection(query, bucket):
    text, matched = outcome_intent(query)
    assert matched == bucket
    assert plan_match(
        SimpleNamespace(name="p", question_patterns=["冷链召回应赔哪些运单？"]), text, None
    )[0]


def test_receipt_questions_keep_scope_and_exclusions():
    plan = SimpleNamespace(name="p", question_patterns=["冷链召回应赔哪些运单？"])
    routed, bucket = outcome_intent("仅 B 批的冷链召回还有多少钱待核实？")
    assert bucket == "uncertain" and plan_match(plan, routed, None)[1] == {"lot": "B"}
    assert not plan_match(plan, outcome_intent("不含 A 批的冷链召回待核实多少钱？")[0], None)[0]
    assert not outcome_intent("还有多少邮件未发送？")[1]


def test_visible_evidence_does_not_disclose_unprojected_filters():
    from ontopulse.retrieval.plans import explain_rows

    steps = [
        dict(id="src", class_name="Shipment", filters={"sensitive": "secret", "status": "signed"}),
        dict(kind="summarize", input="src", key="id"),
    ]
    facts = explain_rows(steps, {"src": [{"id": 1, "status": "signed"}]})
    assert facts == [
        {
            "id": 1,
            "checks": [
                {
                    "source": "Shipment",
                    "field": "status",
                    "value": "signed",
                    "test": "filter_passed",
                }
            ],
        }
    ]
