"""Structural planning, scoped reading and offline, rubric-locked comprehension scoring."""

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.cli import main as cli
from ontopulse.cli.wiki_review import review_wiki
from ontopulse.core.database import dispose_engine
from ontopulse.core.wiki_plan import wiki_plan
from ontopulse.main import create_app


def test_wiki_planning_keeps_both_roles_and_incoming_links(tmp_path: Path, capsys) -> None:
    def item(kind, **data):
        return {"entity_kind": kind, "payload": data}

    items = [
        item("class", name="Ticket", display_name="工单", domain_tag="support"),
        item("class", name="Employee", display_name="员工", domain_tag="people"),
        item("relation", name="owner", source_class_name="Employee", target_class_name="Ticket"),
        item("relation", name="creator", source_class_name="Ticket", target_class_name="Employee"),
        item("rule", name="verify", target_class_name="Employee", description="员工须复核"),
        item(
            "wiki",
            bindings=[{"target_kind": "object", "target_name": "Ticket"}],
            content_markdown="工单",
            source_anchors=["rule:verify"],
        ),
    ]
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps({"items": items}))
    assert (
        cli.main(
            ["mine", "wiki-plan", "--file", str(draft), "--target", "工单", "--check", "--json"]
        )
        == 1
    )
    ticket = json.loads(capsys.readouterr().out)["objects"][0]
    assert ticket["relations"] == ["creator", "owner"]
    assert ticket["other_domains"] == ["people"]
    assert ticket["neighbor_rules_to_review"] == {"Employee": ["verify"]}
    assert ticket["rule_wording"] == {"verify": "员工须复核"}
    assert ticket["missing_terms"] == ["Employee"]
    assert "missing_source" in ticket["issues"]
    items[-1]["payload"].update(
        content_markdown="员工可创建工单，也可负责处理工单。",
        source_anchors=["doc:staff", "wiki:Employee", "rule:verify"],
    )
    assert wiki_plan(items, "Ticket")["ok"]


def test_review_frozen_key_cost_and_protocol(tmp_path: Path, capsys) -> None:
    rubric = tmp_path / "key.json"
    rubric.write_text(json.dumps({"target": "Order", "questions": ["cost", "balance"]}))
    doc = {
        "kind": "wiki",
        "status": "published",
        "content_markdown": "订单",
        "source_anchors": ["wiki:Bill"],
    }
    for name in ["Order", "Bill", "Other"]:
        (tmp_path / (name + ".json")).write_text(
            json.dumps(
                {"found": True, "target_name": name, "primary_wiki": doc}, ensure_ascii=False
            )
        )
    grade = {
        "first": 1,
        "linked": 2,
        "category": "finance",
        "gap": "basis",
        "reason": "Missing unit",
        "sufficient_at": 2,
    }
    data = {
        "rubric_sha256": hashlib.sha256(rubric.read_bytes()).hexdigest(),
        "independent": True,
        "critical_failure": False,
        "violations": [],
        "grades": [grade, grade],
        "reads": [{"file": "Order.json"}, {"file": "Bill.json", "questions": [1, 2]}],
    }
    manifest = tmp_path / "review.json"

    def save():
        manifest.write_text(json.dumps(data))
        return manifest

    assert (
        cli.main(
            [
                "eval",
                "wiki-review",
                "--rubric",
                str(rubric),
                "--file",
                str(save()),
                "--previous",
                str(manifest),
                "--json",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["delta"]["body_chars"] == 0
    assert result["current"]["gaps"] == {"basis": [1, 2]}
    cost = result["current"]["cost"]
    assert cost["articles_per_question"] == [1, 1]
    assert cost["body_chars"] == 4 and cost["response_tokens"] is None
    data["reads"][1]["file"] = "Other.json"
    with pytest.raises(ValueError, match="Uncited"):
        review_wiki(rubric, save())
    data["reads"][1]["file"] = "Bill.json"
    data["reads"][0]["sha256"] = "changed"
    with pytest.raises(ValueError, match="Changed response"):
        review_wiki(rubric, save())
    del data["reads"][0]["sha256"]
    grade["first"] = True
    with pytest.raises(ValueError, match="valid integer"):
        review_wiki(rubric, save())
    grade["first"] = 1
    rubric.write_text(rubric.read_text() + " ")
    with pytest.raises(ValueError, match="digest"):
        review_wiki(rubric, save())


def test_article_cli_preserves_body_and_fails_closed(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        cli,
        "api_request",
        lambda *args, **kw: {
            "found": True,
            "primary_wiki": {
                "content_markdown": "# 工单\n\n证据",
                "is_stale": True,
                "stale_reason": "已变更",
            },
        },
    )
    args = ["--workspace", "test", "schema", "wiki", "Ticket"]
    assert cli.main(args) == 0
    output = capsys.readouterr().out
    assert "已变更" in output and output.endswith("# 工单\n\n证据\n")
    with pytest.raises(SystemExit):
        cli.main([*args, "--focus", "谁负责"])


@pytest.mark.asyncio
async def test_scoped_evidence_and_rule_drift() -> None:
    slug = "read-" + uuid.uuid4().hex[:8]
    root = f"/api/v1/namespaces/{slug}"

    def article(name: str, body: str, anchors: list[str]) -> dict[str, Any]:
        return {
            "slug": name.lower(),
            "title": name,
            "content_markdown": body,
            "bindings": [
                {"target_kind": "object", "target_name": name, "binding_role": "primary_wiki"}
            ],
            "source_anchors": anchors,
        }

    async def publish(client, amount, *docs):
        rule = {
            "name": "review_limit",
            "description": f"付款达到 {amount} 元应复核",
            "expression": f"amount >= {amount}",
        }
        items = [
            {
                "entity_kind": kind,
                "operation": "upsert",
                "triage_bucket": "p1_core",
                "payload": payload,
                "domain_tag": "billing",
                "rationale": "Published company policy",
                "confidence": 0.9,
                "evidences": [
                    {"type": "code_ast", "ref": "billing.py:1", "summary": "review policy"}
                ],
            }
            for kind, payload in [("rule", rule), *(("wiki", d) for d in docs)]
        ]
        proposal = await client.post(
            root + "/changesets/propose",
            json={
                "title": "Update billing",
                "ontology_slug": "billing",
                "ontology_name": "Billing",
                "agent_name": "reader-test",
                "summary": "Billing policy and terms",
                "items": items,
            },
        )
        assert proposal.status_code == 201, proposal.text
        result = await client.post(
            root + "/changesets/" + proposal.json()["changeset_id"] + "/publish",
            json={"approve_all_pending": True},
        )
        assert result.status_code == 200, result.text

    try:
        async with AsyncClient(
            transport=ASGITransport(app=create_app()), base_url="http://test"
        ) as client:
            assert (
                await client.post("/api/v1/namespaces", json={"slug": slug, "name": slug})
            ).status_code == 201
            anchors = ["rule:review_limit", "rule:unknown", "wiki:Bill", "doc:manual"]
            parent = article("Ticket", "## 费用\n付款条件\n\n下单", anchors)
            child = article("Bill", "付款须看发票。", ["wiki:Hidden"])
            await publish(
                client, 10, parent, child, article("Hidden", "付款不能出现在结果中。", [])
            )
            url = root + "/schema/wiki/ticket"
            initial = (await client.get(url)).json()
            assert initial["found"] and "evidence" not in initial
            hit = (await client.get(url, params={"focus": "付款如何复核"})).json()
            assert hit["matched"] and [x["target"] for x in hit["passages"]] == ["Ticket", "Bill"]
            assert hit["unresolved_rules"] == ["unknown"]
            assert "expression" not in hit["rules"][0]
            proof = (await client.get(url, params={"evidence": True})).json()
            assert proof["evidence"]["rules"][0]["expression"] == "amount >= 10"
            assert not (await client.get(url, params={"focus": "缺席"})).json()["matched"]
            await publish(client, 10)
            assert not (await client.get(url)).json()["primary_wiki"]["is_stale"]
            await publish(client, 20, parent)
            stale = (await client.get(url, params={"focus": "付款"})).json()
            assert stale["is_stale"] and not stale["matched"]
            assert not (await client.get(root + "/schema/wiki/bill")).json()["primary_wiki"][
                "is_stale"
            ]
            await publish(client, 30, article("Ticket", "付款满 30 元须复核", anchors))
            assert not (await client.get(url)).json()["primary_wiki"]["is_stale"]
    finally:
        await dispose_engine()
