"""Positive checks for documented identities in the synthetic in-process application."""

import asyncio
import secrets

import httpx
from pipeline import api, base, save

from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine
from ontopulse.main import app


async def run():
    grant = api(
        "/grants", {"name": "qa-reader", "table_allowlist": ["shipments"], "auto_deny_pii": True}
    )
    token = secrets.token_urlsafe()
    get_settings().admin_token = token
    admin = {"X-Admin-Token": token}
    reader = {"X-Grant-Key": grant["api_key"]}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1" + base + "/"
    ) as c:
        result = {}
        rt = (
            await c.post(
                "runtimes/register",
                headers=admin,
                json={
                    "machine_id": "qa-test",
                    "hostname": "local",
                    "cli_command": "codex",
                    "provider": "codex",
                },
            )
        ).json()
        task = (
            await c.post(
                "tasks",
                headers=admin,
                json={
                    "runtime_id": rt["id"],
                    "task_type": "mine_ontology",
                    "title": "authorized session",
                },
            )
        ).json()
        claim = (await c.post("tasks/claim", headers=admin, json={"runtime_id": rt["id"]})).json()
        assert claim["task"]["id"] == task["id"]
        delegated = {"Authorization": "Bearer " + claim["task_token"]}
        for method, path, data, headers in [
            ("GET", "schema/discover", None, reader),
            ("POST", "resolve", {"intent": "查询运单"}, reader),
            ("POST", "query/object", {"class_name": "Shipment"}, reader),
            ("POST", "mcp", {"method": "tools/list"}, reader),
            ("POST", "retrieve/sql", {"sql": "SELECT count(id) AS n FROM shipments"}, reader),
            ("GET", "sources", None, delegated),
            (
                "POST",
                "changesets/propose",
                {
                    "dry_run": True,
                    "title": "demo",
                    "items": [{"entity_kind": "rule", "payload": {"name": "r"}}],
                },
                delegated,
            ),
            ("GET", "sources", None, admin),
        ]:
            principal = (
                "reader" if headers == reader else ("agent" if headers == delegated else "admin")
            )
            res = await c.request(method, path, json=data, headers=headers)
            result[principal + " " + path] = res.status_code
        await c.post(
            f"tasks/{task['id']}/complete",
            headers=admin,
            json={"ok": False, "error_message": "QA only"},
        )
        assert all(200 <= v < 300 for v in result.values()), result
        assert (await c.get("sources", headers=delegated)).status_code == 401
        assert (await c.get("sources", headers=reader)).status_code == 403
        assert (await c.get("sources")).status_code == 401
        assert (
            await c.get("http://test/api/v1/namespaces/other/schema/discover", headers=reader)
        ).status_code == 403
        denied = await c.post("query/object", json={"class_name": "Excursion"}, headers=reader)
        assert not denied.json()["ok"]
        other = await c.post(
            "mcp",
            headers=reader,
            json={
                "method": "tools/call",
                "params": {"name": "onto_catalog", "arguments": {"namespace_slug": "other"}},
            },
        )
        assert other.json()["error"]["code"] == -32003
        await c.delete("grants/" + grant["id"], headers=admin)
        assert (await c.get("schema/discover", headers=reader)).status_code == 403
        result["denials"] = [
            "revoked_key",
            "finished_task",
            "cross_workspace",
            "disallowed_table",
            "no_credentials",
            "consumer_admin",
            "mcp_workspace_override",
        ]
        print(save("auth", result))
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(run())
