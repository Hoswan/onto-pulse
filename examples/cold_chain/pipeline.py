import json
import os
import subprocess

import httpx
from fixture import R, db, port, work

url = os.environ["ONTOPULSE_SERVER_URL"]
ws = os.environ["ONTOPULSE_WORKSPACE"]
base = "/namespaces/" + ws
admin = {"X-Admin-Token": os.environ["ONTOPULSE_ADMIN_TOKEN"]}
out = R / "results"
out.mkdir(exist_ok=True)


def save(name, obj):
    (out / (name + ".json")).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str))
    return obj


def read(name):
    return json.loads((out / (name + ".json")).read_text())


def api(path, body=None, method=None):
    r = httpx.request(
        method or ("GET" if body is None else "POST"),
        url + "/api/v1" + base + path,
        json=body,
        headers=admin,
        timeout=75,
    )
    if r.is_error:
        raise ValueError((path, r.status_code, r.text[:600]))
    return r.json()


def mcp(tool, **args):
    return api(
        "/mcp",
        dict(jsonrpc="2.0", id=2, method="tools/call", params={"name": tool, "arguments": args}),
    )["result"]["structuredContent"]


def cli(*args):
    c = subprocess.run(["ontopulse", *args], capture_output=True, text=True, timeout=80)
    try:
        return json.loads(c.stdout)
    except Exception:
        return {"exit": c.returncode, "error": c.stderr[-500:], "output": c.stdout[-500:]}


def bootstrap():
    root = f"http://127.0.0.1:{port}"
    r = httpx.post(url + "/api/v1/namespaces", headers=admin, json=dict(slug=ws, name="Cold Chain"))
    r.raise_for_status()
    (R / "reader").write_text(
        api("/grants", {"name": "business-reader", "auto_deny_pii": True})["api_key"]
    )
    specs = [
        ("erp", "postgres", dict(url=db.replace("postgresql://", "postgresql+psycopg://"))),
        ("sensors", "duckdb", dict(path=str(work / "lake"))),
        ("qa", "rest_api", dict(base_url=root, openapi_url=root + "/openapi.json")),
        ("exceptions", "mcp_server", dict(endpoint_url=root + "/mcp")),
        ("policy", "documents", dict(path=str(work / "docs"))),
        ("legacy", "codebase", dict(path=str(work / "code"), name="legacy")),
    ]
    ids = {}
    for name, kind, cfg in specs:
        src = api("/sources", dict(kind=kind, name=name, config=cfg))
        ids[name] = sid = src["id"]
        summary = api(f"/sources/{sid}/scan", {})
        print(name, summary.get("sync_status"), summary.get("assets_count"), summary.get("error"))
        save("assets-" + name, api(f"/sources/{sid}/assets"))
    save("sources", ids)


def mine():
    cs = api(
        "/mining/run",
        {
            "ontology_slug": "cold",
            "ontology_name": "Cold Chain",
            "source_ids": list(read("sources").values()),
        },
    )
    d = save("mined", api("/changesets/" + cs["id"]))
    for i in d["items"]:
        p = i["payload_json"]
        print(
            i["entity_kind"],
            p.get("name") or p.get("title"),
            p.get("sql_expression", "")[:200],
            len(i["decision_dossier"].get("evidences", [])),
        )
    print("conflicts", [(c["title"], c["severity"]) for c in d["conflicts"]])


if __name__ == "__main__":
    bootstrap()
    mine()
