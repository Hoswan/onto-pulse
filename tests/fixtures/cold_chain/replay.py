"""Run on a disposable database. ONTOPULSE_REAL_CODEX=1 exercises a local signed-in CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

from checks import QUERY, assertions, consume, cross
from fixture import psycopg
from living import drift, live
from pipeline import R, api, db, mcp, read, save
from scenarios import bad_candidate, release


def candidate(kind, regression=None):
    if os.getenv("ONTOPULSE_REAL_CODEX") == "1":
        subprocess.run(
            [sys.executable, "dispatch.py", kind, *([regression] if regression else [])], check=True
        )
        return read(kind + "-codex")["result_changeset_id"]
    body = json.loads(Path("fix.json" if regression else "mining.json").read_text())
    return api("/changesets/propose", body)["changeset_id"]


def reject(path, body):
    try:
        api(path, body)
    except ValueError as exc:
        assert exc.args[0][1] == 409, exc
        return
    raise AssertionError("unexpected success " + path)


def pages():
    with psycopg.connect(db) as c:
        c.execute(
            "insert into shipments select g,1,'A','DELIVERED',0,10 from generate_series(201,450) g"
        )
    try:
        offset = 0
        cursor = None
        ids = []
        while True:
            page = mcp(
                "onto_query_object",
                class_name="Shipment",
                filters={"status": "DELIVERED"},
                limit=200,
                offset=0 if cursor is not None else offset,
                cursor=cursor,
                fields=["id"],
            )
            ids.extend(r["id"] for r in page["rows"])
            if not page["has_more"]:
                break
            offset = page["next_offset"]
            cursor = page["next_cursor"]
            assert cursor == ids[-1], page.keys()
        assert ids == [101, 102, 103, 104, 107, 108, 109, *range(201, 451)]
        result = api("/retrieve/ask", dict(question=QUERY))
        assert result["data"][0]["amount"] == 3100 and any(
            s["row_count"] == 257 for s in result["steps_executed"]
        )
        agg = mcp(
            "onto_query_object",
            class_name="Shipment",
            filters={"status": "DELIVERED"},
            rollup={"keys": ["lot"], "sums": ["loss_cny"]},
        )
        assert sum(r["count"] for r in agg["rows"]) == 257, agg
        print(save("pages", dict(unique=len(set(ids)), returned=len(ids), groups=len(agg["rows"]))))
    finally:
        with psycopg.connect(db) as c:
            c.execute("delete from shipments where id between 201 and 450")


def main():
    v1 = read("mined")
    cid = v1["changeset"]["id"]
    assert v1["conflicts"] and "DELIVERED" not in v1["conflicts"][0]["description"]
    reject("/changesets/" + cid + "/publish", dict(approve_all_pending=True))
    assert "@example.test" not in str(read("assets-erp"))
    from scenarios import decide

    decide(cid)
    reject("/changesets/" + cid + "/publish", dict(approve_all_pending=True, digest="obsolete"))
    release(cid, 1)
    auto = save("auto", api("/evaluations/runs", {}))
    assert auto["passed_scenarios"] == auto["total_scenarios"] == 4
    assertions()
    baseline = save("baseline", api("/evaluations/runs", {}))
    assert baseline["passed_scenarios"] == 5 and baseline["delta_score"] is None
    plan = candidate("mine_ontology")
    release(plan, 2)
    cross("base", [101, 107, 108], 3100)
    consume("base")
    if os.getenv("ONTOPULSE_REAL_CODEX") == "1":
        subprocess.run([sys.executable, "consumer.py"], check=True)
    bad = bad_candidate()
    diagnostic = save("candidate", api("/evaluations/runs", {"changeset_id": bad}))
    assert diagnostic["is_preview"] and diagnostic["passed_scenarios"] == 5
    fix = candidate("eval_diagnose", bad)
    release(fix, 3)
    checks = {}
    for q, amount in [
        ("帮我看下召回要赔多少钱？", 3100),
        ("B 批召回赔多少？", 900),
        ("B 批有效签收货值是多少？", 3200),
    ]:
        response = api("/retrieve/ask", dict(question=q, domain="cold"))
        assert (
            response["data"]
            and response["data"][0].get("amount", response["data"][0].get("delivered_loss"))
            == amount
        ), (q, response)
        checks[q] = amount
    bound = api("/resolve", dict(intent=QUERY, params={"lot": "B"}))
    assert bound["data"][0]["amount"] == 900
    for params in [{"lot": "A"}, {"unbound": "ignored"}]:
        refused = api("/retrieve/ask", dict(question="B 批召回赔多少？", params=params))
        assert refused["incomplete"] and not refused["data"]
    print(save("scoped", checks))
    reject("/changesets/" + bad + "/publish", dict(approve_all_pending=True))
    live()
    pages()
    offline = R / "offline"
    offline.touch()
    try:
        incomplete = save("incomplete", api("/retrieve/ask", dict(question=QUERY)))
        assert incomplete["incomplete"] and not incomplete["data"]
    finally:
        offline.unlink()
    versions = "/ontologies/cold/versions/"
    reject(versions + "1/restore?expected_version=3", {})
    assert api(versions.rstrip("/"))[0]["version"] == 3
    assert api(versions + "2/restore?expected_version=3", {})["published_version"] == 4
    cross("rollback", [101, 107, 108], 3100)
    # Recover the corrected metric, then re-mine to verify pinned decisions & stable relation counts.
    assert api(versions + "3/restore?expected_version=4", {})["published_version"] == 5
    pre = api("/live-graph/pulse", {})
    rerun = api("/mining/run", {"ontology_slug": "cold", "ontology_name": "Cold Chain"})
    release(rerun["id"], 6)
    post = api("/live-graph/pulse", {})

    def relations(snapshot):
        return sorted(e["label"] for e in snapshot["edges"] if e["kind"] == "relation")

    assert relations(pre) == relations(post)
    assert post["metrics"][0]["live_value"] == 10600
    cross("republished", [101, 107, 108], 3100)
    tr = mcp(
        "onto_report_trace",
        question=QUERY,
        feedback_signal="correction",
        correction_note="超温时长应按每票累计后核算。",
    )
    feedback = api("/traces/mine?ontology_slug=cold", {})
    assert tr["ok"] and feedback["changeset_id"]
    save("feedback", feedback)
    final = save("final", api("/evaluations/runs", {}))
    assert final["passed_scenarios"] == final["total_scenarios"] == 6
    from actions import payout

    payout()
    if os.environ.get("ONTOPULSE_AGENT_LAB")=="1":
        return
    drift()
    result = save("offline-catalog", api("/retrieve/ask", dict(question=QUERY)))
    assert result["incomplete"]
    print("Cold chain assertions passed")


if __name__ == "__main__":
    main()
