"""Acceptance tests for scoped queries, changing facts, release gates and separate duties."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import duckdb
import httpx
import pytest

from ontopulse.connectors.transport import drain, rest_get
from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine
from ontopulse.evaluation.evaluator import _evaluate_assertion
from ontopulse.main import app
from ontopulse.retrieval.intent import metric_match, plan_match
from ontopulse.retrieval.operators import watermark
from ontopulse.retrieval.plans import aggregate


def test_query_language_and_rejections():
    p = SimpleNamespace(name="payout", question_patterns=["召回应赔哪些运单？"])
    assert plan_match(p, "帮我看下召回要赔多少钱？", None)[0]
    assert plan_match(p, "B 批召回赔多少？", None)[1] == {"lot": "B"}
    assert not plan_match(p, "未签收的召回赔多少？", None)[0]
    with pytest.raises(ValueError):
        plan_match(p, "B批召回赔多少", {"lot": "A"})
    m = SimpleNamespace(
        name="收入",
        synonyms=["实收"],
        parameters={"month": {"type": "month", "field": "dt"}},
        sql_expression="select sum(total) from orders o",
    )
    match = metric_match([m], "请问2026年11月实收是多少？", None)
    assert isinstance(match, tuple) and "2026-12-01" in match[1]
    assert metric_match([m], "B 批实收是多少", None)["incomplete"]
    assert metric_match([m], "收入", dict(month="2026-13"))["incomplete"]


def test_operations_periods_cardinality_and_invariants():
    raw = [
        dict(region="华东", month="2026-10-01", v=5, n=10),
        dict(region="华东", month="2026-11-01", v=10, n=0),
    ]
    grouped = aggregate(
        dict(kind="group_by", input="r", keys=["region", "month"], month="month", sums=["v", "n"]),
        {"r": raw},
    )
    assert grouped[0] == dict(region="华东", month="2026-10", v=5, n=10, count=1)
    ratio = aggregate(dict(kind="ratio", input="g", numerator="v", denominator="n"), {"g": grouped})
    assert [r["ratio"] for r in ratio] == ["0.5", None]
    period = aggregate(
        dict(kind="period_change", input="g", field="v", keys=["region"], month="month"),
        {"g": grouped},
    )
    assert [r["period_change"] for r in period] == [None, 1]
    join = dict(
        kind="left_join",
        input="g",
        right="d",
        key="month",
        right_key="month",
        columns={"value": "v"},
    )
    joined = aggregate(join, {"g": grouped, "d": grouped[:1]})
    assert [r["value"] for r in joined] == [5, None]
    with pytest.raises(ValueError):
        aggregate(join, {"g": grouped, "d": grouped * 2})
    for kind, field, expected in [
        ("unique", "region", False),
        ("nonnegative", "n", True),
        ("lte", "v", False),
    ]:
        assert (
            _evaluate_assertion(dict(type=kind, field=field, other="n"), dict(data=grouped))[0]
            == expected
        )
    assert _evaluate_assertion(
        dict(type="item_count", field="ids", value=2), dict(data=[{"ids": [1, 2]}])
    )[0]
    with pytest.raises(ValueError):
        watermark(
            dict(class_name="Sales", as_of="at", max_age_seconds=60),
            [dict(at="2020-01-01T00:00:00Z")],
            datetime.now(UTC),
        )


def test_http_paging_backoff_and_incomplete():
    calls = []

    def upstream(req):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={"items": [2]}
            if req.url.params.get("token") == "one"
            else {"items": [1], "next_token": "one"},
        )

    with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
        assert rest_get(
            client, "https://local.test/x", {}, {"pagination": {"param": "token"}}, {}
        ) == [1, 2]
    assert len(calls) == 3
    for page in [{"items": [], "next_token": "stuck"}, {"has_more": True}, {"nextToken": "x"}]:
        with pytest.raises(ValueError):
            drain(lambda _, page=page: page, {}, {"pagination": {"items": "items"}})
    with pytest.raises(ValueError):
        drain(lambda _: {"next_token": "x"}, {}, {})


async def test_dynamic_release_keyset_sessions_and_action_approval(tmp_path, monkeypatch):
    token = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "admin_token", token)
    ns = "decision-" + token[:8]
    root = f"/api/v1/namespaces/{ns}"
    admin = {"X-Admin-Token": token}
    path = tmp_path / "facts.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute(
            """CREATE TABLE orders AS SELECT i AS id, CASE WHEN i%2=0 THEN 'east' ELSE 'west' END AS region, 1 AS amount, DATE '2026-11-01' AS dt FROM range(1000000) t(i)"""
        )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers=admin
        ) as c:

            async def post(route, **data):
                res = await c.post(root + route, json=data)
                assert res.is_success, res.text
                return res.json()

            async def publish(cid):
                route = "/changesets/" + cid
                trial = await post(route + "/preview")
                assert trial["ready"], trial
                return await post(
                    route + "/publish", approve_all_pending=True, digest=trial["digest"]
                )

            assert (await c.post("/api/v1/namespaces", json={"name": ns, "slug": ns})).is_success
            source = await post(
                "/sources", name="orders", kind="duckdb", config=dict(path=str(path))
            )
            await post("/sources/" + source["id"] + "/scan")
            await publish(
                (await post("/mining/run", ontology_slug="sales", ontology_name="Sales"))["id"]
            )
            catalog = (await c.get(root + "/schema/discover")).json()
            obj = next(o["name"] for o in catalog["objects"] if o["queryable"])
            roll = await post(
                "/query/object", class_name=obj, rollup=dict(keys=["region"], sums=["amount"])
            )
            assert [r["amount"] for r in roll["rows"]] == [500000, 500000], roll
            metric = await post(
                "/metrics",
                name="paid",
                synonyms=["实收"],
                ontology_slug="sales",
                sql_expression="SELECT SUM(amount) AS paid FROM orders",
                parameters=dict(month=dict(type="month", field="dt")),
            )
            assert not (await c.get(root + "/metrics")).json()
            await post(
                "/evaluations/scenarios",
                name="live",
                question="实收",
                scope={"mode": "live"},
                assertions=[dict(type="nonnegative", field="paid")],
            )
            await post(
                "/evaluations/scenarios",
                name="historical",
                question="实收",
                scope={"mode": "historical", "params": {"month": "2026-11"}},
                assertions=[dict(type="value_equals", field="paid", value=1000000)],
            )
            route = "/changesets/" + metric["changeset_id"]
            trial = await post(route + "/preview")
            assert trial["passed"] == 2, trial
            with duckdb.connect(str(path)) as db:
                db.execute("INSERT INTO orders VALUES (1000000,'west',200,DATE '2026-12-01')")
            release = await post(
                route + "/publish", approve_all_pending=True, digest=trial["digest"]
            )
            assert release["after"]["paid"]["value"] == 1000200
            independent = tmp_path / "independent.duckdb"
            with duckdb.connect(str(independent)) as db:
                db.execute("create table ledger as select 1000200 as settled")
            ledger = await post(
                "/sources", name="ledger", kind="duckdb", config=dict(path=str(independent))
            )
            await post("/sources/" + ledger["id"] + "/scan")
            reference = await post(
                "/metrics",
                name="settled",
                ontology_slug="books",
                sql_expression="select sum(settled) as settled from ledger",
            )
            await publish(reference["changeset_id"])
            await post(
                "/evaluations/scenarios",
                name="independent",
                question="实收",
                scope={"mode": "live"},
                assertions=[
                    dict(
                        type="reconcile",
                        question="settled",
                        field="paid",
                        reference_field="settled",
                    )
                ],
            )
            actual = await post("/evaluations/runs")
            assert actual["total_scenarios"] == actual["passed_scenarios"] == 3, actual
            with duckdb.connect(str(independent)) as db:
                db.execute("update ledger set settled=settled-10")
            assert (await post("/evaluations/runs"))["passed_scenarios"] == 2
            with duckdb.connect(str(independent)) as db:
                db.execute("update ledger set settled=settled+10")
            reviewer = await post("/grants", role="steward", name="reviewer")
            engineer = await post("/grants", role="data_engineer", name="builder")
            reader = await post(
                "/grants", name="east", row_filters={"orders": {"region": ["east"]}}
            )
            engine_auth = {"X-Grant-Key": engineer["api_key"]}
            approval = {"X-Grant-Key": reviewer["api_key"]}
            target = await post(
                "/sources",
                name="actions",
                kind="rest_api",
                config={"base_url": "https://upstream.test"},
            )
            assert (
                await c.post(
                    root + "/sources/" + target["id"] + "/probe", json={"action": "call_request"}
                )
            ).status_code == 403
            act = await post(
                "/actions",
                name="notify",
                input_schema={
                    "type": "object",
                    "required": ["amount"],
                    "properties": {"amount": {"type": "integer"}},
                },
                data_source_id=target["id"],
                binding_spec={"method": "POST", "path": "/local"},
            )
            assert not (await c.get(root + "/actions")).json()
            assert (
                await c.post(
                    root + "/changesets/" + act["changeset_id"] + "/publish",
                    headers=engine_auth,
                    json={},
                )
            ).status_code == 403
            await publish(act["changeset_id"])
            request = dict(action_name="notify", params={"amount": 1})
            preview = await post("/exec/action", **request, dry_run=True)
            assert preview["state"] == "preview" and "request_id" not in preview
            assert not (await c.get(root + "/action-requests?mine=true")).json()
            trial = await post("/exec/action", **request, submit=True)
            uid = trial["request_id"]
            assert not (await post("/exec/action", **request, request_id=uid))["ok"]
            assert (await c.post(root + f"/action-requests/{uid}/approve")).status_code == 403
            assert (
                await c.post(root + f"/action-requests/{uid}/approve", headers=approval)
            ).is_success
            assert not (
                await post(
                    "/exec/action", action_name="notify", params={"amount": 2}, request_id=uid
                )
            )["ok"]
            effects = []

            def probe(action, params):
                effects.append(action)
                return SimpleNamespace(ok=True, summary="done", data={})

            monkeypatch.setattr(
                "ontopulse.retrieval.resolver.build_connector",
                lambda *_: SimpleNamespace(probe=probe),
            )
            assert (await post("/exec/action", **request, request_id=uid))["ok"]
            assert not (await post("/exec/action", **request, request_id=uid))["ok"]
            assert effects == ["call_request"]
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as browser:
                marker = {"X-Onto-Client": "studio"}
                res = await browser.post(
                    "/api/v1/session",
                    headers={**marker, "Authorization": "Bearer " + reader["api_key"]},
                )
                assert "HttpOnly" in res.headers["set-cookie"]
                assert (await browser.get("/api/v1/session")).json()["role"] == "consumer"
                assert len((await browser.get("/api/v1/namespaces")).json()) == 1
                assert (await browser.get(root + "/sources")).status_code == 403
                assert (
                    await browser.post(root + "/retrieve/ask", json=dict(question="实收"))
                ).status_code == 403
                result = (
                    await browser.post(
                        root + "/retrieve/ask", headers=marker, json=dict(question="实收")
                    )
                ).json()
                assert result["data"] == [{"paid": 500000}], result
                assert (await c.delete(root + "/grants/" + reader["id"])).is_success
                assert (await browser.get("/api/v1/session")).status_code in (401, 403)
            entries = (await c.get(root + "/audit")).json()
            assert any(
                "orders" in e["detail"]["objects"] and e["actor"] == "grant:" + reader["id"]
                for e in entries
            )
            assert token not in str(entries)
    finally:
        await dispose_engine()


async def test_oidc_nonce_and_signature(monkeypatch):
    import time
    from urllib.parse import parse_qs, urlparse

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    from ontopulse.api import identity
    from ontopulse.core.database import get_session_factory
    from ontopulse.core.security import sha256_text
    from ontopulse.models.orm import GrantProfile, Namespace

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = "https://login.test"
    cfg = get_settings()
    monkeypatch.setattr(cfg, "admin_token", uuid.uuid4().hex)
    monkeypatch.setattr(cfg, "oidc_issuer", issuer)
    monkeypatch.setattr(cfg, "oidc_client_id", "studio")
    monkeypatch.setattr(cfg, "oidc_redirect_uri", "https://test/api/v1/session/callback")
    try:
        async with get_session_factory()() as db:
            ns = Namespace(name="oidc", slug="oidc-" + uuid.uuid4().hex[:8])
            db.add(ns)
            await db.flush()
            grant = GrantProfile(
                namespace_id=ns.id,
                name="oidc",
                role="consumer",
                api_key_hash=sha256_text(uuid.uuid4().hex),
            )
            db.add(grant)
            await db.commit()
            monkeypatch.setattr(cfg, "oidc_grants", {"reader": str(grant.id)})
        claims = {
            "sub": "reader",
            "iat": int(time.time()),
            "iss": issuer,
            "aud": "studio",
            "exp": int(time.time()) + 300,
            "nonce": "wrong",
        }

        def provider(request):
            if request.url.path.endswith("configuration"):
                return httpx.Response(
                    200,
                    json={
                        "issuer": issuer,
                        "authorization_endpoint": issuer + "/authorize",
                        "token_endpoint": issuer + "/token",
                        "jwks_uri": issuer + "/keys",
                    },
                )
            if request.url.path == "/keys":
                return httpx.Response(
                    200,
                    json={
                        "keys": [
                            {
                                **jwt.algorithms.RSAAlgorithm.to_jwk(
                                    key.public_key(), as_dict=True
                                ),
                                "kid": "one",
                                "alg": "RS256",
                            }
                        ]
                    },
                )
            assert b"code_verifier=" in request.content
            return httpx.Response(
                200,
                json={
                    "id_token": jwt.encode(claims, key, algorithm="RS256", headers={"kid": "one"})
                },
            )

        client = httpx.AsyncClient
        async with client(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as browser:
            monkeypatch.setattr(
                identity.httpx,
                "AsyncClient",
                lambda **kw: client(transport=httpx.MockTransport(provider), **kw),
            )
            response = await browser.get("/api/v1/session/oidc")
            params = parse_qs(urlparse(response.headers["location"]).query)
            assert params["code_challenge_method"] == ["S256"]
            url = "/api/v1/session/callback?code=test&state=" + params["state"][0]
            assert (await browser.get(url)).status_code == 403
            claims["nonce"] = params["nonce"][0]
            assert (await browser.get(url)).status_code == 303
            who = (await browser.get("/api/v1/session")).json()
            assert who["role"] == "consumer" and who["workspace"] == ns.slug
            assert (await browser.get(url)).status_code == 400
    finally:
        await dispose_engine()


def test_alert_formats_and_oauth(monkeypatch):
    from ontopulse.connectors.transport import headers
    from ontopulse.worker.alerts import send

    seen = []

    def post(url, json, **_):
        seen.append(json)
        return httpx.Response(200, json={"code": 0}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    for name in ["slack", "feishu", "wecom", "dingtalk"]:
        send({"kind": name, "url": "https://test/notify"}, "结构已变更")
    assert len(seen) == 4 and all("结构已变更" in str(x) for x in seen)

    def exchange(req):
        assert req.url.path == "/token" and b"client_credentials" in req.content
        return httpx.Response(200, json={"access_token": uuid.uuid4().hex})

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(exchange), **kw)
    )
    cfg = {
        "oauth2": {
            "token_url": "https://local.test/token",
            "client_id": "app",
            "client_secret": "demo",
        }
    }
    assert headers(cfg, {})["Authorization"] != headers(cfg, {})["Authorization"]


def test_signed_off_mcp_action_is_separate_from_read_probe(monkeypatch):
    from ontopulse.connectors.mcp_source import McpSourceConnector

    m = McpSourceConnector(config={"endpoint_url": "https://mcp.test"})
    calls = []

    def request(name="", args=None):
        if not name:
            return {}, {"tools": [{"name": "create_case", "annotations": {"readOnlyHint": False}}]}
        calls.append(name)
        return {}, {"structuredContent": {"id": 1}}

    monkeypatch.setattr(m, "_request", request)
    assert not m.probe("call_tool", {"tool_name": "create_case"}).ok
    assert m.execute_approved("create_case", {}).ok
    assert calls == ["create_case"]
