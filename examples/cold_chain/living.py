from checks import QUERY, cross
from fixture import duckdb, events, psycopg
from pipeline import R, api, db, json, mcp, read, save, work


def state(lots, waived):
    (R / "state.json").write_text(json.dumps({"lots": lots, "waived_ids": waived}))


def edit_db(amount):
    with psycopg.connect(db) as c:
        c.execute("update shipments set loss_cny=%s where id=101", (amount,))


def edit_lake(minutes):
    file = work / "lake" / "excursions.parquet"
    con = duckdb.connect()
    con.execute("create table events(shipment_id int,minutes_over int)")
    con.executemany(
        "insert into events values(?,?)", [(sid, minutes if sid == 102 else v) for sid, v in events]
    )
    con.execute("copy events to ? (format parquet)", [str(file)])
    con.close()


def live():
    try:
        state(["A"], [103])
        cross("rest", [101, 108], 2200)
        state(["A"], [103, 108])
        cross("mcp", [101], 1200)
        edit_db(1300)
        cross("pg", [101], 1300)
        pulse = save("pulse-changed", api("/live-graph/pulse", {}))
        assert pulse["metrics"][0]["live_value"] == 10700
        print("new pulse", pulse["metrics"][0]["live_value"])
        edit_lake(30)
        cross("parquet", [101, 102], 2000)
    finally:
        state(["A", "B"], [103])
        edit_db(1200)
        edit_lake(29)
    cross("restored", [101, 107, 108], 3100)


def drift():
    f = work / "lake/excursions.parquet"
    g = work / "excursions.offline"
    f.rename(g)
    try:
        path = "/sources/" + read("sources")["sensors"] + "/scan"
        summary = api(path, {})
        print("scan", str(summary)[:360])

        def first():
            return api("/experiences")[0]["trust_status"]

        before = first()
        assert before == "stale"
        assert api("/retrieve/ask", dict(question=QUERY))["incomplete"]
        assert not next(c for c in mcp("onto_catalog")["objects"] if c["name"] == "Excursion")[
            "queryable"
        ]
        assert not mcp("onto_query_object", class_name="Excursion")["ok"]
        dr = api("/mining/drift")
        cs = api("/changesets")
        autos = [c for c in cs if c["origin"] == "drift_reinduce"]
        details = api("/changesets/" + autos[0]["id"]) if autos else {}
        print(
            "staleness",
            before,
            first(),
            dr["stale_recipes_marked"],
            dr["broken_groundings_count"],
            len(autos),
        )
        print("catalog", [c for c in mcp("onto_catalog")["objects"] if c["name"] == "Excursion"])
        print(
            "draft",
            [
                (
                    a["entity_kind"],
                    a["payload_json"].get("name"),
                    a["payload_json"].get("sql_expression"),
                )
                for a in details.get("items", [])
            ],
        )
        save(
            "drift",
            dict(
                scan=summary,
                prior=before,
                after=first(),
                report=dr,
                drafts=autos,
                detail=details,
                discovery=mcp("onto_catalog"),
                query=mcp("onto_query_object", class_name="Excursion"),
            ),
        )
    finally:
        g.rename(f)
        api(path + "?auto_drift=false", {})
