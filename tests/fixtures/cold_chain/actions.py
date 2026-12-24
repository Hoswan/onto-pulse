"""A disposable finance endpoint, separate principals, and evidence checked against the actual ledger."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import httpx
from checks import QUERY
from fixture import R, db, port, psycopg
from living import state
from pipeline import api, base, save, url
from scenarios import release


def payout():
    def grant(role, name):
        return api("/grants", {"name": name, "role": role})

    requester = grant("consumer", "售后专员")
    other = grant("consumer", "普通查询")
    finance = grant("steward", "财务复核")
    outside = grant(
        "steward", "财务主管" if os.environ.get("ONTOPULSE_AGENT_LAB") == "1" else "其他审批人"
    )
    destination = api(
        "/sources",
        dict(
            kind="rest_api",
            name="模拟财务系统",
            config={"base_url": f"http://127.0.0.1:{port}/finance"},
        ),
    )
    name = "recall_payout"
    recipe = api("/retrieve/ask", dict(question=QUERY, domain="cold"))["recipe"]["name"]
    action = {
        "name": name,
        "display_name": "发起赔付",
        "ontology_slug": "cold",
        "description": "核准后向模拟财务系统提交整份赔付清单。",
        "data_source_id": destination["id"],
        "binding_spec": {"method": "POST", "path": "/pay"},
        "input_schema": {
            "type": "object",
            "required": ["shipment_ids", "total_cny", "lines"],
            "properties": {
                "shipment_ids": {"type": "array", "uniqueItems": True},
                "lines": {"type": "array", "minItems": 1},
                "total_cny": {"type": "integer", "minimum": 1},
            },
        },
        "policy": {
            "recipe": recipe,
            "bindings": {"shipment_ids": "ids", "total_cny": "amount", "lines": "items"},
            "conditions": [
                {
                    "scope": "summary",
                    "field": "amount",
                    "op": "lte",
                    "value": 3500,
                    "label": "单次赔付不超过 3,500 元",
                },
                {
                    "scope": "each",
                    "field": "loss_cny",
                    "op": "gt",
                    "value": 0,
                    "label": "每票赔付大于 0 元",
                },
                {
                    "scope": "each",
                    "field": "lot",
                    "op": "in",
                    "value": ["A", "B"],
                    "label": "仅受理 A、B 批次",
                },
            ],
            "submit_roles": ["consumer"],
            "review_roles": ["steward"],
            "submit_grants": [requester["id"]],
            "review_grants": [finance["id"]],
            "once_per_object": True,
            "receipt_field": "receipt_id",
        },
    }
    if os.environ.get("ONTOPULSE_AGENT_LAB") == "1":
        from ontopulse.cli import config

        action["policy"].update(
            receipt_path="/receipts/{request_id}",
            auto_approve_up_to=1000,
            second_review_above=2500,
            second_review_grants=[outside["id"]],
        )
        proposed = api("/actions", action)
        release(proposed["changeset_id"], 7)
        for role, user in [
            ("sales", requester),
            ("first", finance),
            ("second", outside),
            ("reader", other),
        ]:
            config.CONFIG_ROOT = R / role / ".ontopulse"
            config.save_profile(
                server_url=url,
                workspace=os.environ["ONTOPULSE_WORKSPACE"],
                grant_key=user["api_key"],
            )
        assert api("/action-history") == [] and not (R / "ledger.jsonl").exists()
        return
    if os.environ.get("ONTOPULSE_BROWSER") == "1":
        subprocess.run(
            ["node", "browser.cjs"],
            input=json.dumps({"action": action}),
            text=True,
            check=True,
            timeout=100,
        )
        definition = api("/actions")[0]
        assert definition["name"] == name
        for k, v in action["policy"].items():
            assert definition["policy"][k] == v, k
    else:
        proposed = api("/actions", action)
        assert not api("/actions")
        release(proposed["changeset_id"], 7)
    endpoint = url + "/api/v1" + base

    def call(who, path, body=None, expect=200):
        r = httpx.request(
            "GET" if body is None else "POST",
            endpoint + path,
            headers={"X-Grant-Key": who["api_key"]},
            json=body,
            timeout=45,
        )
        assert r.status_code == expect, (r.status_code, r.text[:320])
        return r.json()

    def ask(who=requester, q=QUERY):
        return call(who, "/retrieve/ask", dict(question=q))

    def submit(token, who=requester, params=None):
        return call(
            who,
            "/exec/action",
            dict(
                action_name=name,
                decision_token=token,
                submit=True,
                params=params or {},
                note="已复核运单",
            ),
        )

    def approve(uid, who=finance, expect=200, allow=True):
        return call(
            who,
            f"/action-requests/{uid}/approve?approve={str(allow).lower()}",
            {"note": "财务复核"},
            expect,
        )

    def execute(uid, who=requester, params=None):
        return call(
            who, "/exec/action", dict(action_name=name, request_id=uid, params=params or {})
        )

    def change(sql):
        with psycopg.connect(db) as c:
            c.execute(sql)

    answer = ask()
    assert answer["data"] == [{"ids": [101, 107, 108], "amount": 3100, "count": 3}], answer
    token = answer["actions"][0]["token"]
    assert "actions" not in ask(other)
    assert not submit(token, other)["ok"] and not submit(token, params={"total_cny": 1})["ok"]
    assert not submit(None)["ok"] and not submit("invalid")["ok"]
    assert not submit(ask(q="B 批召回赔多少？")["actions"][0]["token"], other)["ok"]

    # An explicitly delegated CLI user sees only the B-lot result for this question.
    def cli(*argv):
        result = subprocess.run(
            ["ontopulse", "--json", *argv],
            capture_output=True,
            text=True,
            timeout=45,
            env={
                **os.environ,
                "ONTOPULSE_GRANT_KEY": requester["api_key"],
                "ONTOPULSE_ADMIN_TOKEN": "",
            },
        )
        assert result.returncode == 0, result.stderr[:200]
        return json.loads(result.stdout)

    lot = cli("query", "ask", "B 批召回赔多少？")
    preview = cli("exec", name, "--decision-token", lot["actions"][0]["token"], "--dry-run")
    assert preview["state"] == "preview" and not api("/action-history")
    trial = cli("exec", name, "--decision-token", lot["actions"][0]["token"], "--submit")
    assert trial["validated_params"] == {
        "total_cny": 900,
        "shipment_ids": [107],
        "lines": [{"id": 107, "amount": 900}],
    }
    assert approve(trial["request_id"], allow=False)["state"] == "rejected"
    print("Scoped CLI B-lot decision: shipment 107, CNY 900, rejected without payment")
    change("update shipments set loss_cny=1800 where id=101")
    try:
        assert "blocked" in ask()["actions"][0]
        assert not submit(token)["ok"]
    finally:
        change("update shipments set loss_cny=1200 where id=101")
    uid = submit(token)["request_id"]
    assert call(other, "/action-requests") == call(outside, "/action-requests") == []
    call(other, "/action-history", expect=403)
    assert not call(outside, "/action-history")
    assert call(finance, "/action-requests?count=true") == {"count": 1}
    assert call(requester, "/action-requests?count=true") == {"count": 0}
    approve(uid, requester, 403)
    approve(uid, outside, 403)
    assert approve(uid, allow=False)["state"] == "rejected"
    assert not execute(uid)["ok"]
    uid = submit(token)["request_id"]
    state(["A", "B"], [103, 107])
    try:
        assert approve(uid)["state"] == "invalidated"
    finally:
        state(["A", "B"], [103])
    uid = submit(token)["request_id"]
    assert approve(uid)["state"] == "approved"
    swap = "update shipments set loss_cny=2200-loss_cny where id in (101,108)"
    change(swap)
    try:
        assert ask()["data"] == answer["data"] and not execute(uid)["ok"]
    finally:
        change(swap)
    assert not (R / "ledger.jsonl").exists()
    if os.environ.get("ONTOPULSE_BROWSER") == "1":
        subprocess.run(
            ["node", "browser.cjs"],
            input=json.dumps([requester["api_key"], finance["api_key"]]),
            text=True,
            check=True,
            timeout=100,
        )
        uid = call(requester, "/action-requests?mine=true")[0]["id"]
    else:
        uid = submit(token)["request_id"]
        assert not execute(uid)["ok"] and approve(uid)["ok"]
        assert not execute(uid, other)["ok"] and not execute(uid, params={"total_cny": 1})["ok"]
        second = submit(token)["request_id"]
        assert approve(second)["ok"]
        with ThreadPoolExecutor(3) as pool:
            submissions = list(pool.map(execute, [uid, uid, second]))
        uid = next(x["request_id"] for x in submissions if x["ok"])
        assert sum(bool(x["ok"]) for x in submissions) == 1, submissions
    assert not execute(uid)["ok"]
    assert not submit(token)["ok"]
    assert "blocked" in ask(q="B 批召回赔多少？")["actions"][0]
    history = call(finance, "/action-history")
    record = next(r for r in history if r["id"] == uid)
    assert record["actor"] != record["reviewer"]
    assert record["decision"]["target_name"] == "模拟财务系统"
    assert len(record["decision"]["steps"]) > 1
    assert [e["state"] for e in record["history"]] == [
        "pending",
        "approved",
        "dispatching",
        "succeeded",
    ], record
    assert record["history"][-1]["note"] == "FIN-" + uid
    lines = [{"id": 101, "amount": 1200}, {"id": 107, "amount": 900}, {"id": 108, "amount": 1000}]
    expected = {"shipment_ids": [101, 107, 108], "total_cny": 3100, "lines": lines}
    ledger = [json.loads(line) for line in (R / "ledger.jsonl").read_text().splitlines()]
    assert ledger == [{"request": uid, "body": expected}], ledger
    assert record["decision"]["items"] == lines and record["decision"]["version"] == 7
    logs = call(finance, "/audit")
    events = [entry["detail"] for entry in logs if entry["detail"].get("request_id") == uid]
    assert {"pending", "approved", "succeeded"} <= {e["outcome"] for e in events}, events
    save("payout", {"audit": history, "ledger": ledger, "events": events})
    print("Payout verified", uid, "one submission, 3 lines, CNY 3100")
