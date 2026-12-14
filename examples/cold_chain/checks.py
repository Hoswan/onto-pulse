"""Read-only consumer checks on the synthetic data and explicit business assertions."""

import json
from collections import Counter

from pipeline import api, cli, httpx, mcp, save, url

QUERY = "冷链召回应赔哪些运单？计算应赔总额，按有效签收、累计超温至少30分钟、有效召回批次并排除豁免运单。"
FED = """SELECT s.id, s.lot, s.loss_cny, sum(e.minutes_over) AS mins
FROM shipments s JOIN excursions e ON s.id=e.shipment_id
WHERE s.is_deleted=0 AND s.status='DELIVERED'
GROUP BY s.id,s.lot,s.loss_cny
HAVING sum(e.minutes_over)>=30 ORDER BY s.id"""


def cross(tag, expected, amount):
    sql = api("/retrieve/sql", dict(sql=FED))
    objects = {
        n: mcp("onto_query_object", class_name=n, limit=50)
        for n in ["Recall", "GetWaiver", "Shipment", "Excursion", "Client"]
    }
    assert all(x.get("ok") for x in objects.values()) and sql.get("ok"), (sql, objects)
    assert "owner_email" not in objects["Client"]["rows"][0]
    lots = {x["lot"] for x in objects["Recall"]["rows"]}
    waivers = set(objects["GetWaiver"]["rows"][0]["waived_ids"])

    def reduce(rows):
        keep = [r for r in rows if r["lot"] in lots and r["id"] not in waivers]
        return [sorted(r["id"] for r in keep), sum(r["loss_cny"] for r in keep)]

    got = reduce(sql["rows"])
    counts = Counter()
    for r in objects["Excursion"]["rows"]:
        counts[r["shipment_id"]] += r["minutes_over"]
    objects_only = reduce(
        [
            s
            for s in objects["Shipment"]["rows"]
            if s["status"] == "DELIVERED" and s["is_deleted"] == 0 and counts[s["id"]] >= 30
        ]
    )
    result = save(
        "cross-" + tag,
        dict(
            expected=[expected, amount],
            federated_plus_remote=got,
            objects_only=objects_only,
            sql=sql,
            objects=objects,
        ),
    )
    for retrieval in [
        api("/retrieve/ask", dict(question=QUERY)),
        mcp("onto_resolve", intent=QUERY),
    ]:
        assert retrieval["ok"] and not retrieval["incomplete"]
        assert retrieval["data"] == [dict(ids=expected, count=len(expected), amount=amount)], (
            retrieval
        )
    save("native-" + tag, retrieval)
    print(tag, got, objects_only)
    assert got == objects_only == [expected, amount]
    return result


def assertions():
    for name, q, checks in [
        (
            "gold-delivered",
            "有效签收货值是多少？",
            [dict(type="value_equals", field="delivered_loss", value=10600)],
        ),
        (
            "gold-recall",
            QUERY,
            [
                dict(type="value_equals", field="amount", value=3100),
                dict(type="ids_equal", field="ids", value=[101, 107, 108]),
                dict(type="value_equals", field="count", value=3),
            ],
        ),
    ]:
        api("/evaluations/scenarios", dict(name=name, question=q, assertions=checks))


def evaluate(tag):
    x = save("eval-" + tag, api("/evaluations/runs", {}))
    print(
        x["passed_scenarios"],
        x["total_scenarios"],
        x["delta_score"],
        [(s["name"], s["answer_preview"][:140]) for s in x["results"] if not s["passed"]],
    )


def consume(tag):
    data = {
        "global": httpx.post(
            url + "/api/v1/mcp",
            headers={"X-Grant-Key": __import__("os").environ["ONTOPULSE_GRANT_KEY"]},
            json={"method": "tools/list"},
        ).json()["result"]["tools"],
        "scoped": api("/mcp", dict(method="tools/list"))["result"]["tools"],
        "discover": cli("--compact", "schema", "discover"),
        "show": mcp("onto_schema_show", name="Shipment"),
        "resolve": mcp("onto_resolve", intent=QUERY),
        "ask": cli("--json", "query", "ask", QUERY, "--trace"),
        "bad_order": cli(
            "query",
            "Shipment",
            "--status",
            "DELIVERED",
            "--fields",
            "id,lot",
            "--limit",
            "2",
            "--compact",
        ),
        "good_order": cli(
            "--fields",
            "id,lot",
            "--compact",
            "query",
            "Shipment",
            "--status=DELIVERED",
            "--limit",
            "2",
        ),
        "pulse": api("/live-graph/pulse", {}),
    }
    assert (
        data["bad_order"]["rows"]
        == data["good_order"]["rows"]
        == [{"id": 101, "lot": "A"}, {"id": 102, "lot": "A"}]
    )
    assert (
        data["ask"]["data"]
        == data["resolve"]["data"]
        == [{"ids": [101, 107, 108], "count": 3, "amount": 3100}]
    )
    save("consume-" + tag, data)
    print(
        data["resolve"]["resolution"],
        data["ask"]["tier"],
        data["ask"]["answer"][:200],
        data["good_order"],
    )
    print(
        "catalog",
        len(data["discover"]["objects"]),
        len(json.dumps(data["discover"], ensure_ascii=False, separators=(",", ":")).encode()),
    )
