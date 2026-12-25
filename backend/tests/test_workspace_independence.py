"""Unrelated workspaces must not inherit a sample's vocabulary or decisions."""

import uuid
from types import SimpleNamespace

from ontopulse.evaluation.trace_miner import _generalize_arg_val
from ontopulse.mining.agents import _infer_domain, run_multi_agent_synthesis
from ontopulse.models.enums import AssetKind
from ontopulse.models.orm import PhysicalAsset
from ontopulse.retrieval.intent import match_recipes, plan_match, scope_labels


def test_reusable_steps_generalize_identifiers_from_any_domain():
    assert _generalize_arg_val("telescope_id", "north") == "<telescope_id>"
    assert _generalize_arg_val("station_ids", ["x", "y"]) == "<station_ids>"
    assert _generalize_arg_val("valid", "yes") == "yes"


def test_declared_scope_labels_only():
    spec = {"lot": {"label": "地块"}, "id": {"label": "编号"}, "foo": {}}
    assert scope_labels(spec, {"lot": "C", "foo": 1}) == {"lot": "地块"}
    assert not scope_labels(None, {"lot": "C"})


def test_outcome_projection_respects_local_phrasing_and_object_types():
    custom = SimpleNamespace(name="status", question_patterns=["召回待核实金额是多少？"])
    payout = SimpleNamespace(name="policy", question_patterns=["召回应赔哪些运单？"])
    scores, bucket = match_recipes([payout, custom], "召回待核实金额是多少？", None)
    assert not bucket and scores[1][0] == 3
    assert not match_recipes([], "召回待核实金额是多少？", None)[1]
    assert not match_recipes([payout], "预算待核实金额是多少？", None)[1]
    scores, bucket = match_recipes([payout], "仅 B 批的召回还有多少钱待核实？", None)
    assert bucket == "uncertain" and scores[0][0] and scores[0][1] == {"lot": "B"}
    other = SimpleNamespace(name="policy", question_patterns=["保险应赔哪些保单？"])
    assert plan_match(other, "保险赔多少钱？", None)[0]
    assert not plan_match(other, "保险赔哪些运单？", None)[0]


async def test_sql_rules_and_derived_metrics_use_source_evidence():
    assert _infer_domain("MembershipRecord") == "core"
    assert _infer_domain("WarehouseOrder") == "order"
    asset = PhysicalAsset(
        id=uuid.uuid4(),
        name="record_summary",
        kind=AssetKind.SQL_MODEL,
        is_active=True,
        source_anchor="code/summary.sql",
        metadata_json={
            "referenced_tables": ["public.records"],
            "where_filters": ["active = 1"],
            "sql_text": "SELECT value AS gross_gmv, label AS carrier FROM records WHERE active = 1",
        },
    )
    bundle = await run_multi_agent_synthesis([asset], [], "https://example.org/", set())
    rules = [r for r in bundle.proposals if r.entity_kind == "rule"]
    assert rules and rules[0].domain_tag == "core"
    metrics = [r.payload for r in bundle.proposals if r.entity_kind == "metric"]
    assert [m["name"] for m in metrics] == ["total_gross_gmv"]
    assert "净GMV" not in metrics[0]["synonyms"]
