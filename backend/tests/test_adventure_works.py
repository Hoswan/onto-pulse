"""Exercise the shipped sample through the same public endpoints as the console."""

import uuid
from decimal import Decimal

import httpx

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine
from ontopulse.main import app
from ontopulse.mining.joins import join_pairs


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
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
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
            assert (
                await client.post(
                    root + "-occupied/views", json={"slug": "custom", "name": "custom"}
                )
            ).is_success
            assert (await client.post(root + "-occupied/demo/bootstrap")).status_code == 409
            assert (await client.get(root + "-occupied/sources")).json() == []
            proposal = await post("/demo/bootstrap")
            assert (await post("/demo/bootstrap"))["changeset_id"] == proposal["changeset_id"]
            path = "/changesets/" + proposal["changeset_id"]
            items = (await client.get(root + path)).json()["items"]
            blockers = [i for i in items if i["triage_bucket"] == "p0_conflict"]
            assert len(blockers) == 3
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
            assert (published["classes_published"], published["relations_published"]) == (24, 31)
            assert len((await client.get(root + "/views")).json()) == 5
            reader = await post(
                "/grants", role="consumer", name="line", table_allowlist=["assembly_part"]
            )
            auth = {"X-Grant-Key": reader["api_key"]}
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
            assert len(checks) == 12 and all(a["passed"] for a in checks)
            params = {"case_code": "SIM-0524"}
            result = await post(
                "/query/operator", operator="QualityCase.trace_dealers", params=params, limit=200
            )
            rows = result["rows"]
            assert len({r["owner"] for r in rows}) == 15
            assert len({r["customer_id"] for r in rows}) == 81
            assert sum(r["lines"] for r in rows) == 699
            assert {(r["buyer"], r["quality_owner"], r["supplier_name"]) for r in rows} == {
                ("AW-250", "AW-211", "Varsity Sport Co.")
            }
            assert all(r["models"] and r["order_ids"] for r in rows)
            assert sum(r["orders"] for r in rows) == 82
            assert sum(Decimal(str(r["amount_usd"])) for r in rows) == Decimal("1924864.14")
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
            case = next(v for v in cases if v["name"] == "check_exposed_customers")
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
