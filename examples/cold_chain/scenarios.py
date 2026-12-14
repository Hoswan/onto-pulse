"""Business truth is independent of the submitted implementation."""

from pipeline import api, save, work


def decide(cid, all_items=False):
    path = "/changesets/" + cid
    for item in api(path)["items"]:
        if item["decision_status"] == "pending" and (
            all_items or item["triage_bucket"] == "p0_conflict" or item["entity_kind"] == "conflict"
        ):
            api(
                path + "/items/" + item["id"],
                dict(decision_status="approved", human_rationale="已按签收规范和边界样本核对"),
                "PATCH",
            )


def release(cid, version):
    path = "/changesets/" + cid
    decide(cid)
    trial = save("preview" + str(version), api(path + "/preview", {}))
    assert trial["ready"], trial
    if version == 2:
        # The two amounts remain identical, but the proposed recipient set changes.
        from fixture import db, psycopg
        from living import state

        def swap():
            with psycopg.connect(db) as conn:
                conn.execute("update shipments set loss_cny=3500-loss_cny where id in (101,103)")

        swap()
        try:
            state(["A", "B"], [101])
            changed = save("different-ids", api(path + "/preview", {}))
            assert changed["samples"][0]["answer"] == trial["samples"][0]["answer"]
            assert changed["samples"][0]["checksum"] != trial["samples"][0]["checksum"]
            assert changed["passed"] == 5
            try:
                api(path + "/publish", dict(approve_all_pending=True, digest=trial["digest"]))
            except ValueError as exc:
                assert exc.args[0][1] == 409 and "重新试算" in exc.args[0][2]
            else:
                raise AssertionError("obsolete confirmation accepted")
        finally:
            swap()
            state(["A", "B"], [103])
    published = save(
        "v" + str(version),
        api(path + "/publish", dict(approve_all_pending=True, digest=trial["digest"])),
    )
    assert (
        published["published_version"] == version
        and published["after"]["delivered_loss"]["value"] == 10600
    )
    print("released", version, published["checks"], published["passed"])


def bad_candidate():
    body = dict(
        title="回归测试 · 旧服务含取消单",
        ontology_slug="cold",
        items=[
            dict(
                entity_kind="metric",
                payload=dict(
                    name="delivered_loss",
                    sql_expression=(work / "code/legacy.sql").read_text(),
                    unit="CNY",
                    bound_class_name="Shipment",
                ),
            )
        ],
    )
    cid = api("/changesets/propose", body)["changeset_id"]
    decide(cid, True)
    path = "/changesets/" + cid
    trial = save("regression", api(path + "/preview", {}))
    assert (
        not trial["ready"]
        and trial["passed"] == 5
        and trial["after"]["delivered_loss"]["value"] == 18600
    ), trial
    try:
        api(path + "/publish", dict(approve_all_pending=True))
    except ValueError as exc:
        assert exc.args[0][1] == 409
    else:
        raise AssertionError("bad version published")
    assert (
        api("/retrieve/ask", dict(question="有效签收货值是多少？"))["data"][0]["delivered_loss"]
        == 10600
    )
    return cid
