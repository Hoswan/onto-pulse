"""Exercise the shipped sample through the same public endpoints as the console."""

import csv
import hashlib
import json
import re
import uuid
from collections import Counter
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.mining.adventure import SAMPLE_VERSION, verify_structure
from ontopulse.mining.joins import join_pairs
from ontopulse.models.orm import Changeset, DataSource, Namespace

SAMPLE = Path(__file__).resolve().parents[2] / "examples/adventure_works"


def test_archived_proposal_rejects_changed_join():
    original = json.loads((SAMPLE / "mined/proposal.json").read_text())
    changed = json.loads((SAMPLE / "mined/proposal.json").read_text())
    relation = next(i["payload"] for i in changed["items"] if i["entity_kind"] == "relation")
    relation["resolution_spec_json"]["source_field"] = "different_role_id"
    with pytest.raises(ValueError, match="关系不一致"):
        verify_structure(changed, original)


def test_replay_keeps_scan_conflicts_and_requires_review_of_new_ones():
    def conflict(name):
        return {
            "entity_kind": "conflict",
            "payload": {"name": name},
            "triage_bucket": "p0_conflict",
        }

    baseline = {"items": [conflict("enum_drift")]}
    reviewed = {"items": [conflict("enum_drift"), conflict("missing_validity")]}
    verify_structure(baseline, reviewed)
    with pytest.raises(ValueError, match="扫描发现的冲突"):
        verify_structure(baseline, {"items": [conflict("missing_validity")]})
    reviewed["items"][1]["triage_bucket"] = "p2_batch"
    with pytest.raises(ValueError, match="逐项评审"):
        verify_structure(baseline, reviewed)


def test_capture_matches_receipts_and_all_wiki_bindings():
    capture = SAMPLE / "mined"
    manifest = json.loads((capture / "run.json").read_text())
    proposal = json.loads((capture / "proposal.json").read_text())
    submitted = json.loads((capture / "submit.json").read_text())
    dry_run = json.loads((capture / "dry-run.json").read_text())
    assert manifest["sample_version"] == SAMPLE_VERSION
    assert submitted["ok"] and dry_run["ok"]
    assert submitted["changeset_id"] == manifest["changeset_id"]
    assert submitted["mining_mode"] == proposal["mining_mode"] == "agent_l1_l2"
    assert submitted["items_count"] == len(proposal["items"])
    assert Counter(i["entity_kind"] for i in proposal["items"]) == manifest["submitted"]
    assert (
        hashlib.sha256((capture / "calls.ndjson").read_bytes()).hexdigest()
        == manifest["cli_log_sha256"]
    )
    assert (
        hashlib.sha256((capture / "onto-mine.md").read_bytes()).hexdigest()
        == manifest["skill_sha256"]
    )
    calls = [json.loads(line) for line in (capture / "calls.ndjson").read_text().splitlines()]
    completed = [c["argv"] for c in calls if c["status"] == 0 and "--help" not in c["argv"]]
    assert [args[:2] for args in completed[:2]] == [["schema", "discover"], ["mine", "baseline"]]
    proposals = [c for c in completed if c[:2] == ["proposal", "submit"]]
    assert len(proposals) >= 2 and all("--dry-run" in c for c in proposals[:-1])
    assert "--dry-run" not in proposals[-1]
    kinds = {"class": "object", "relation": "relation", "metric": "metric", "operator": "operator"}
    targets = {
        (kinds[it["entity_kind"]], it["payload"]["name"])
        for it in proposal["items"]
        if it["entity_kind"] in kinds
    }
    primary = [
        (b["target_kind"], b["target_name"])
        for it in proposal["items"]
        if it["entity_kind"] == "wiki"
        for b in it["payload"]["bindings"]
        if b["binding_role"] == "primary_wiki"
    ]
    assert len(primary) == len(targets) and set(primary) == targets
    assert any(c[:2] == ["mine", "wiki-plan"] and "--check" in c for c in completed)
    assert set(manifest["articles"]) == {
        "SalesOrder",
        "Invoice",
        "QualityCase",
        "Incident",
        "WorkOrder",
    }
    names = {name for _, name in targets}
    rules = {i["payload"]["name"] for i in proposal["items"] if i["entity_kind"] == "rule"}
    for item in proposal["items"]:
        if item["entity_kind"] != "wiki":
            continue
        for ref in item["payload"].get("source_anchors", []):
            if ref.startswith("rule:"):
                assert ref[5:] in rules
            if ref.startswith("wiki:"):
                assert ref[5:].split(".")[-1] in names


async def check_standard_submission(client, slug, proposal, manifest, items, overview):
    """Submit through the normal Agent API in a space containing only source data."""

    async def bindings(space):
        base = "/api/v1/namespaces/" + space
        sources = (await client.get(base + "/sources")).json()
        ids = {}
        for src in sources:
            folder = src["name"].removeprefix("aw-")
            ids[manifest["source_ids"][folder]] = src["id"]
            assets = (await client.get(f"{base}/sources/{src['id']}/assets")).json()
            index = {a["qualified_name"]: a for a in assets}
            for uid, (key, name) in manifest["assets"].items():
                if key == folder:
                    ids[uid] = index[name]["id"]
            if folder == "codebase":
                ids["repo:codebase@local"] = index["repo:codebase"]["source_anchor"]
        ids["/ns/" + manifest["workspace"] + "/"] = "/ns/" + space + "/"
        return ids

    def rebind(data, ids):
        text = json.dumps(data, ensure_ascii=False)
        bound = json.loads(re.sub("|".join(map(re.escape, ids)), lambda m: ids[m[0]], text))
        if isinstance(data, dict):
            for orig, item in zip(data["items"], bound["items"], strict=True):
                if orig["entity_kind"] in {"wiki", "playbook"}:
                    item["payload"]["content_markdown"] = orig["payload"]["content_markdown"]
        return bound

    fresh = slug + "-raw"
    base = "/api/v1/namespaces/" + fresh
    original = await bindings(slug)
    target = await bindings(fresh)
    baseline = (await client.post(base + "/mining/baseline", json={})).json()
    body = rebind(proposal, target)
    verify_structure(baseline, body)
    preflight = (
        await client.post(base + "/changesets/propose", json={**body, "dry_run": True})
    ).json()
    assert preflight["ok"]
    assert preflight["requires_human_approval_count"] == sum(
        item["triage_bucket"] == "p0_conflict" for item in items
    )
    assert (await client.get(base + "/changesets")).json() == []
    submitted = (await client.post(base + "/changesets/propose", json=body)).json()
    path = base + "/changesets/" + submitted["changeset_id"]
    detail = (await client.get(path)).json()
    assert "sample" not in detail["changeset"]["summary_json"]
    assert detail["changeset"]["summary_json"]["mining_mode"] == "agent_l1_l2"

    # Compare every payload, evidence, approval level and domain, excluding local IDs.
    def records(values):
        return sorted(
            json.dumps(
                {
                    k: v[k]
                    for k in (
                        "entity_kind",
                        "operation",
                        "domain_tag",
                        "triage_bucket",
                        "payload_json",
                        "decision_dossier",
                    )
                },
                sort_keys=True,
            )
            for v in values
        )

    mapping = {original[k]: target[k] for k in original}
    assert records(rebind(items, mapping)) == records(detail["items"])
    for item in detail["items"]:
        if item["triage_bucket"] == "p0_conflict":
            assert (
                await client.patch(
                    path + "/items/" + item["id"],
                    json={
                        "decision_status": "approved",
                        "human_rationale": "Verified against the sample data",
                    },
                )
            ).is_success
    preview = (await client.post(path + "/preview")).json()
    assert preview["ready"], preview["failures"]
    assert (
        await client.post(
            path + "/publish", json={"digest": preview["digest"], "approve_all_pending": True}
        )
    ).is_success
    current = (await client.get(base + "/live-graph/overview")).json()

    def graph(data):
        names = {o["id"]: (o["ontology_slug"], o["name"]) for o in data["classes"]}
        return (
            sorted((o["name"], o["domain_tag"], o["display_name"]) for o in data["classes"]),
            sorted(
                (
                    names[r["source"]],
                    names[r["target"]],
                    r["label"],
                    r["display_name"],
                    r["cardinality"],
                )
                for r in data["edges"]
                if r["kind"] == "relation"
            ),
            sorted(m["name"] for m in data["metrics"]),
        )

    assert graph(current) == graph(overview)
    articles = {
        b["target_name"]: item["payload"]["content_markdown"]
        for item in proposal["items"]
        if item["entity_kind"] == "wiki"
        for b in item["payload"]["bindings"]
        if b["target_kind"] == "object" and b["binding_role"] == "primary_wiki"
    }
    for target, file in manifest["articles"].items():
        article = articles[target]
        assert (SAMPLE / "mined" / file).read_text(encoding="utf-8") == article
        for space in (slug, fresh):
            wiki = (await client.get(f"/api/v1/namespaces/{space}/schema/wiki/{target}")).json()
            assert wiki["primary_wiki"]["status"] == "published"
            assert not wiki["primary_wiki"]["is_stale"]
            assert wiki["primary_wiki"]["content_markdown"] == article
    for item in detail["items"]:
        if item["entity_kind"] != "operator":
            continue
        op = item["payload_json"]
        query = {
            "operator": op["bound_class_name"] + "." + op["name"],
            "params": op["query_contract_json"]["sample_params"],
            "limit": 200,
        }
        for offset in range(0, 1000, 200):
            query["offset"] = offset
            a = (await client.post(base + "/query/operator", json=query)).json()
            b = (
                await client.post("/api/v1/namespaces/" + slug + "/query/operator", json=query)
            ).json()
            assert a["ok"] and b["ok"] and a["rows"] == b["rows"]
            assert a["has_more"] == b["has_more"]
            if not a["has_more"]:
                break
        else:
            pytest.fail("Unexpected additional page")


def check_referential_integrity(items):
    lake = SAMPLE / "lake"
    tables = {}
    for path in lake.glob("*.csv"):
        with path.open(encoding="utf8") as f:
            tables["".join(part.capitalize() for part in path.stem.split("_"))] = list(
                csv.DictReader(f)
            )
    assert sum(len(rows) for rows in tables.values()) == 43095
    for rows in tables.values():
        assert rows and len({r["id"] for r in rows}) == len(rows)
    foreign_keys = {
        (name, k) for name, rows in tables.items() for k in rows[0] if k.endswith("_id")
    }
    for item in items:
        if item["entity_kind"] != "relation":
            continue
        edge = item["payload_json"]
        source, target = edge["source_class_name"], edge["target_class_name"]
        field = edge["resolution_spec_json"]["source_field"]
        foreign_keys.remove((source, field))
        ids = {row["id"] for row in tables[target]}
        assert all(not row[field] or row[field] in ids for row in tables[source]), (
            source,
            field,
            target,
        )
    assert not foreign_keys


def test_aliased_joins_keep_roles_and_decline_ambiguous_evidence():
    pairs = list(
        join_pairs("""
        SELECT * FROM parts p
        JOIN bom b ON p.id=b.assembly_id
        JOIN parts c ON b.component_id=c.id
        JOIN other o ON b.id=o.bom_id AND o.active=1;
        WITH s AS (SELECT id FROM sales) SELECT * FROM s JOIN events e ON e.sid=s.id;
        SELECT * FROM t JOIN u ON foo_id=id
    """)
    )
    assert pairs == [("bom", "assembly_id", "parts", "id"), ("bom", "component_id", "parts", "id")]


async def test_manufacturing_release_trace_and_dual_control(monkeypatch):
    token = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "admin_token", token)
    slug = "factory-" + token[:8]
    root = "/api/v1/namespaces/" + slug

    async def check_visibility(scope, receive, send):
        # ASGITransport normally waits for dependency cleanup, unlike an HTTP client.
        # Verify visibility on a second connection as soon as we announce success.
        async def on_send(message):
            if message["type"] == "http.response.start" and message["status"] == 201:
                path = scope["path"]
                if path in (root + "/demo/bootstrap", root + "-raw/demo/bootstrap"):
                    space = path.split("/")[-3]
                    model = DataSource if space == slug + "-raw" else Changeset
                    async with get_session_factory()() as session:
                        visible = await session.scalar(
                            select(model.id)
                            .join(Namespace, model.namespace_id == Namespace.id)
                            .where(Namespace.slug == space)
                        )
                        assert visible is not None, "Sample import returned before commit"
            await send(message)

        await app(scope, receive, on_send)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=check_visibility),
            base_url="http://test",
            headers={"X-Admin-Token": token},
        ) as client:

            async def post(path, **body):
                r = await client.post(root + path, json=body)
                assert r.is_success, r.text[:500]
                return r.json()

            assert (
                await client.post("/api/v1/namespaces", json={"name": slug, "slug": slug})
            ).is_success
            occupied = slug + "-occupied"
            assert (
                await client.post("/api/v1/namespaces", json={"slug": occupied, "name": occupied})
            ).is_success
            custom = {"slug": "custom", "name": "custom", "class_names": ["Node"]}
            created = await post("-occupied/views", **custom)
            assert "perspective" not in created and "layer" not in created
            [original] = (await client.get(root + "-occupied/views")).json()
            duplicate = await client.post(
                root + "-occupied/views?create_only=true", json={**custom, "name": "replacement"}
            )
            assert duplicate.status_code == 409
            assert (await client.get(root + "-occupied/views")).json() == [original]
            assert (await client.post(root + "-occupied/demo/bootstrap")).status_code == 409
            assert (await client.get(root + "-occupied/sources")).json() == []
            raw = slug + "-raw"
            assert (
                await client.post("/api/v1/namespaces", json={"slug": raw, "name": raw})
            ).is_success
            scan = await post("-raw/demo/bootstrap?sources_only=true")
            assert scan["status"] == "scanned" and len(scan["sources_scanned"]) == 3
            for route in ("/changesets", "/evaluations/scenarios", "/tasks"):
                assert (await client.get(root + "-raw" + route)).json() == []
            assert (await client.post(root + "-raw/demo/bootstrap")).status_code == 409
            proposal = await post("/demo/bootstrap")
            assert (await post("/demo/bootstrap"))["changeset_id"] == proposal["changeset_id"]
            path = "/changesets/" + proposal["changeset_id"]
            items = (await client.get(root + path)).json()["items"]
            check_referential_integrity(items)
            summary = proposal["mining_summary"]
            assert (
                summary["sample_version"] == SAMPLE_VERSION
                and summary["mining_mode"] == "sample_replay"
            )
            capture = SAMPLE / "mined"
            original = (capture / "proposal.json").read_bytes()
            manifest = json.loads((capture / "run.json").read_text())
            assert summary["recorded_run"]["changeset_id"] == manifest["changeset_id"]
            assert summary["recorded_run"]["skill_sha256"] == manifest["skill_sha256"]
            assert (
                hashlib.sha256(original).hexdigest() == summary["recorded_run"]["proposal_sha256"]
            )
            assert (await client.get(root + "/tasks")).json() == []
            assert all(i["entity_kind"] != "action" for i in items)
            data = json.dumps(items)
            assert manifest["workspace"] not in data
            assert all(x not in data for x in manifest["source_ids"].values())
            assert all(x not in data for x in manifest["assets"])
            assert (
                len(items)
                == len(json.loads(original)["items"])
                == sum(manifest["submitted"].values())
            )
            blockers = [i for i in items if i["triage_bucket"] == "p0_conflict"]
            assert len(blockers) == 9 + manifest["submitted"].get("conflict", 0)
            blocked = await client.post(root + path + "/preview")
            assert blocked.status_code == 409 or not blocked.json()["ready"]
            for item in blockers:
                r = await client.patch(
                    root + path + "/items/" + item["id"],
                    json={"decision_status": "approved", "human_rationale": "核查范围与样本一致"},
                )
                assert r.is_success, r.text
            trial = await post(path + "/preview")
            assert trial["ready"], trial["failures"]
            assert all(t["passed"] for t in trial["business"])
            published = await post(
                path + "/publish", digest=trial["digest"], approve_all_pending=True
            )
            assert (published["classes_published"], published["relations_published"]) == (66, 113)
            assert published["wikis_published"] == manifest["submitted"]["wiki"]
            views = (await client.get(root + "/views")).json()
            assert views == []  # No private view layout in the sample workspace.
            proposed_domains = {
                i["payload_json"]["name"]: i["domain_tag"]
                for i in items
                if i["entity_kind"] == "class"
            }
            overview = (await client.get(root + "/live-graph/overview")).json()
            await check_standard_submission(
                client, slug, json.loads(original), manifest, items, overview
            )
            assert len(overview["classes"]) == 66
            assert {c["name"]: c["domain_tag"] for c in overview["classes"]} == proposed_domains
            # A fresh mining run can group services, infrastructure and incidents differently.
            # Test each real domain against the proposal, including completely disjoint scopes.
            assert len(set(proposed_domains.values())) > 1
            operators = [i["payload_json"] for i in items if i["entity_kind"] == "operator"]
            metrics = [i["payload_json"] for i in items if i["entity_kind"] == "metric"]
            by_domain = {}
            for domain in set(proposed_domains.values()):
                assert domain
                scoped = (
                    await client.get(root + "/schema/discover", params={"domain": domain})
                ).json()
                expected_names = {k for k, v in proposed_domains.items() if v == domain}
                assert {o["name"] for o in scoped["objects"]} == expected_names
                assert {o["qualified_name"] for o in scoped["operators"]} == {
                    f"{p['bound_class_name']}.{p['name']}"
                    for p in operators
                    if p["bound_class_name"] in expected_names
                }
                assert {m["name"] for m in scoped["metrics"]} == {
                    p["name"] for p in metrics if p["bound_class_name"] in expected_names
                }
                by_domain[domain] = scoped
            zone = by_domain[proposed_domains["Incident"]]
            assert [o["qualified_name"] for o in zone["operators"]] == ["Incident.trace_impact"]
            assert {m["name"] for m in zone["metrics"]} == {
                "delayed_order_count",
                "delayed_customer_count",
            }
            assert not zone["actions"]
            assert len([e for e in overview["edges"] if e["kind"] == "relation"]) == 113
            catalog = (await client.get(root + "/schema/discover")).json()
            assert {o["name"] for o in catalog["objects"]} == {
                o["name"] for o in overview["classes"]
            }
            assert len(catalog["domains"]) == len(set(proposed_domains.values()))
            assert len(catalog["operators"]) == 3
            assert len(catalog["playbooks"]) == manifest["submitted"]["playbook"] >= 3
            assert len(catalog["metrics"]) == 9
            exported = (await client.get(root + "/export")).json()
            assert exported["views"] == []
            await post("/views", slug="mix", name="mix", class_names=["AssemblyPart", "Middleware"])
            reader = await post(
                "/grants", role="consumer", name="line", table_allowlist=["assembly_part"]
            )
            auth = {"X-Grant-Key": reader["api_key"]}
            denied = await client.post(root + "/views", headers=auth, json=custom)
            assert denied.status_code == 403
            overview = await client.get(root + "/live-graph/overview", headers=auth)
            assert overview.status_code == 200, overview.text
            data = overview.json()
            assert [o["name"] for o in data["classes"]] == ["AssemblyPart"]
            assert not data["metrics"] and not data["edges"]
            assert all(
                k not in overview.text
                for k in ("sql_expression", "groundings", "primary_table", "row_count", "join_hint")
            )
            assert (await client.get(root + "/live-graph", headers=auth)).status_code == 403
            assert (await client.get(root + "/metrics", headers=auth)).json() == []
            catalog = (await client.get(root + "/schema/discover", headers=auth)).json()
            assert [o["name"] for o in catalog["objects"]] == ["AssemblyPart"]
            scoped_views = (await client.get(root + "/views", headers=auth)).json()
            assert scoped_views and all(v["class_names"] == ["AssemblyPart"] for v in scoped_views)
            runs = (await client.get(root + "/evaluations/runs")).json()
            checks = [
                a
                for t in runs[0]["results"]
                for a in t["assertions"]
                if a["type"] == "relation_exists"
            ]
            assert len(checks) == 35 and all(a["passed"] for a in checks)
            for code, count in [("OPS-010", 12), ("OPS-007", 0), ("unknown", 0)]:
                report = await post(
                    "/query/operator",
                    operator="Incident.trace_impact",
                    params={"incident_code": code},
                    limit=200,
                )
                assert report["ok"], report
                syncs = report["rows"]
                assert len(syncs) == len({r["order_id"] for r in syncs}) == count
                if count:
                    assert len({r["customer_id"] for r in syncs}) == 11
                    assert {
                        (r["on_call"], r["service_name"], r["hostname"], r["topic"]) for r in syncs
                    } == {("AW-265", "erp-worker", "node-02-1", "erp.updates")}
            for region, count, balance in [("*", 18, "207275.51"), ("France", 2, "60499.22")]:
                report = await post(
                    "/query/operator",
                    operator="Invoice.review_overdue",
                    params={"region": region, "as_of_date": "2024-07-31"},
                    limit=200,
                )
                assert report["ok"], report
                bills = report["rows"]
                if region == "*":
                    overdue = {r["order_id"]: Decimal(str(r["balance_usd"])) for r in bills}
                assert len(bills) == len({row["invoice_id"] for row in bills}) == count
                assert all(
                    row["finance_owner"] and row["sales_owner"] and float(row["balance_usd"]) > 0
                    for row in bills
                )
                assert sum(Decimal(str(row["balance_usd"])) for row in bills) == Decimal(balance)
            # Without historical ledger and ticket states, changing just the cutoff would
            # return the current balance under a misleading historical date.
            for date in ("2024-07-15", "2024-08-31"):
                report = await post(
                    "/query/operator",
                    operator="Invoice.review_overdue",
                    params={"region": "*", "as_of_date": date},
                    limit=200,
                )
                assert report["ok"] and report["rows"] == [] and not report["has_more"]
            params = {"case_code": "SIM-0524"}
            rows = []
            for offset in (0, 200, 400, 600):
                result = await post(
                    "/query/operator",
                    operator="QualityCase.trace_exposure",
                    params=params,
                    limit=200,
                    offset=offset,
                )
                assert result["ok"] and result["has_more"] == (offset < 600)
                assert result["next_offset"] == (offset + 200 if offset < 600 else None)
                rows.extend(result["rows"])
            assert len(rows) == len({r["line_id"] for r in rows}) == 699
            assert len({r["owner"] for r in rows}) == 15
            assert len({r["customer_id"] for r in rows}) == 81
            assert sum(r["quantity"] for r in rows) == 2477
            assert {(r["buyer"], r["quality_owner"], r["supplier_name"]) for r in rows} == {
                ("AW-250", "AW-211", "Varsity Sport Co.")
            }
            orders = {r["order_id"] for r in rows}
            assert len(orders) == 82
            assert sum(Decimal(str(r["line_value"])) for r in rows).quantize(
                Decimal("0.01")
            ) == Decimal("1924864.14")
            overlap = orders & overdue.keys()
            assert overlap == {51092, 51104, 51116, 51152}
            assert sum(overdue[i] for i in overlap) == Decimal("37136.51")
            # Write capability is a separate, manually proposed simulation. It is
            # never attached to the recorded read-only Agent proposal.
            lake = next(
                i["payload_json"]["data_source_id"] for i in items if i["entity_kind"] == "operator"
            )
            simulation = await post(
                "/actions",
                ontology_slug="enterprise-domain",
                name="OpenQualityReview",
                display_name="模拟发起批次复核",
                description="仅生成演练回执，不对外发送。需另一位审批人确认。",
                binding_kind="simulation",
                target_class_name="QualityCase",
                data_source_id=lake,
                requires_confirmation=True,
                input_schema={
                    "type": "object",
                    "required": ["case_code"],
                    "additionalProperties": False,
                    "properties": {
                        "case_code": {"type": "string", "enum": ["SIM-0524"], "title": "事件编号"}
                    },
                },
                policy={
                    "mode": "generic",
                    "fact_checks": [
                        {
                            "label": "核查事件仍存在且对应采购行 706",
                            "target_class": "QualityCase",
                            "filters": {
                                "case_code": "{{params.case_code}}",
                                "purchase_line_id": 706,
                            },
                            "op": "count_eq",
                            "value": 1,
                        }
                    ],
                    "receipt_field": "receipt",
                    "submit_roles": ["admin", "data_engineer", "consumer"],
                    "review_roles": ["steward", "admin"],
                    "conditions": [
                        {
                            "label": "仅限模拟核查事件",
                            "scope": "params",
                            "field": "case_code",
                            "op": "eq",
                            "value": "SIM-0524",
                        }
                    ],
                },
            )
            manual = "/changesets/" + simulation["changeset_id"]
            reviewed_item = await client.patch(
                root + manual + "/items/" + simulation["id"],
                json={"decision_status": "approved", "human_rationale": "Test simulation only"},
            )
            assert reviewed_item.is_success
            dry = await post(manual + "/preview")
            assert dry["ready"], dry["failures"]
            await post(manual + "/publish", digest=dry["digest"], approve_all_pending=True)
            action = dict(action_name="OpenQualityReview", simulation_only=True)
            assert not (
                await post("/exec/action", **action, params={"case_code": "other"}, submit=True)
            )["ok"]
            assert (await post("/exec/action", **action, params=params, dry_run=True))["ok"]
            request = await post("/exec/action", **action, params=params, submit=True)
            assert request["state"] == "pending"
            uid = request["request_id"]
            approve = root + "/action-requests/" + uid + "/approve"
            assert (await client.post(approve)).is_error
            reviewer = await post("/grants", role="steward", name="quality")
            reviewed = await client.post(approve, headers={"X-Grant-Key": reviewer["api_key"]})
            assert reviewed.json()["state"] == "approved", reviewed.text
            receipt = await post("/exec/action", **action, request_id=uid)
            assert receipt["ok"] and receipt["receipt"] == "SIM-" + uid, receipt
            assert not (await post("/exec/action", **action, request_id=uid))["ok"]
            history = (await client.get(root + "/action-requests/" + uid)).json()["history"]
            assert [h["state"] for h in history] == [
                "pending",
                "approved",
                "dispatching",
                "succeeded",
            ]
            assert uid in (await client.get(root + "/audit")).text
            # A good total is insufficient when the graph's business path is wrong.
            cases = (await client.get(root + "/evaluations/scenarios")).json()
            case = next(v for v in cases if v["name"] == "check_quality_exposure_customers")
            check = next(a for a in case["assertions"] if a["type"] == "relation_exists")
            check["target"] = "SalesOrder"
            route = "/evaluations/scenarios/" + case["id"]
            assert (
                await client.patch(root + route, json={"assertions": case["assertions"]})
            ).is_success
            failure = await post(route + "/run")
            failed = [a for a in failure["assertions"] if not a["passed"]]
            assert not failure["passed"] and [a["type"] for a in failed] == ["relation_exists"]
    finally:
        await dispose_engine()
