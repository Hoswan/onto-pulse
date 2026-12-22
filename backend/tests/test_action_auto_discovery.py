"""E2E tests for zero-manual-form Action auto-discovery, 1-click proposal, and Agent-proposed actions."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select

from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.models.enums import AssetKind
from ontopulse.models.orm import DataSource, Namespace, PhysicalAsset


@pytest.mark.asyncio
async def test_action_auto_discovery_one_click_and_agent_proposal() -> None:
    slug = f"act-auto-{uuid.uuid4().hex[:8]}"
    await dispose_engine()

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=30.0,
        ) as client:
            # 1. Create workspace + register a REST API source
            r = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Action Auto Test"})
            assert r.status_code == 201, r.text

            r_src = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "ops-gateway",
                    "kind": "rest_api",
                    "config": {"base_url": "http://127.0.0.1:19999"},
                },
            )
            assert r_src.status_code == 201, r_src.text
            src_id = uuid.UUID(r_src.json()["id"])

            # Seed scanned API assets (1 read-only GET, 1 receipt GET, 2 write POST endpoints)
            async with get_session_factory()() as db:
                ns = await db.scalar(select(Namespace).where(Namespace.slug == slug))
                assert ns is not None
                src = await db.get(DataSource, src_id)
                assert src is not None
                db.add_all(
                    [
                        PhysicalAsset(
                            namespace_id=ns.id,
                            data_source_id=src.id,
                            kind=AssetKind.API_ENDPOINT,
                            source_anchor="openapi:ops-gateway",
                            content_hash="test-hash",
                            name="list_services",
                            qualified_name="ops:GET:/services",
                            description="List all services",
                            metadata_json={"method": "GET", "path": "/services", "read_only": True},
                        ),
                        PhysicalAsset(
                            namespace_id=ns.id,
                            data_source_id=src.id,
                            kind=AssetKind.API_ENDPOINT,
                            source_anchor="openapi:ops-gateway",
                            content_hash="test-hash",
                            name="get_receipt",
                            qualified_name="ops:GET:/traffic/receipts/{request_id}",
                            description="Lookup traffic throttle receipt",
                            metadata_json={
                                "method": "GET",
                                "path": "/traffic/receipts/{request_id}",
                                "read_only": True,
                            },
                        ),
                        PhysicalAsset(
                            namespace_id=ns.id,
                            data_source_id=src.id,
                            kind=AssetKind.API_ENDPOINT,
                            source_anchor="openapi:ops-gateway",
                            content_hash="test-hash",
                            name="throttle_traffic",
                            qualified_name="ops:POST:/traffic/throttle",
                            description="对指定服务下发限流策略",
                            metadata_json={
                                "method": "POST",
                                "path": "/traffic/throttle",
                                "read_only": False,
                                "input_schema": {
                                    "type": "object",
                                    "properties": {
                                        "app_name": {"type": "string"},
                                        "qps_limit": {"type": "integer"},
                                    },
                                    "required": ["app_name", "qps_limit"],
                                },
                            },
                        ),
                        PhysicalAsset(
                            namespace_id=ns.id,
                            data_source_id=src.id,
                            kind=AssetKind.API_ENDPOINT,
                            source_anchor="openapi:ops-gateway",
                            content_hash="test-hash",
                            name="drain_node",
                            qualified_name="ops:POST:/nodes/drain",
                            description="摘除异常节点流量",
                            metadata_json={
                                "method": "POST",
                                "path": "/nodes/drain",
                                "read_only": False,
                                "input_schema": {
                                    "type": "object",
                                    "properties": {"node_id": {"type": "string"}},
                                    "required": ["node_id"],
                                },
                            },
                        ),
                    ]
                )
                await db.commit()

            # 2. Verify GET /actions/candidates discovers only the 2 write endpoints + auto-matches receipt_path
            r_cands = await client.get(f"/api/v1/namespaces/{slug}/actions/candidates")
            assert r_cands.status_code == 200, r_cands.text
            cands = r_cands.json()
            assert len(cands) == 2
            throttle = next(c for c in cands if c["suggested_name"] == "throttle_traffic")
            assert throttle["binding_kind"] == "api_endpoint"
            assert throttle["binding_spec"] == {"method": "POST", "path": "/traffic/throttle"}
            assert throttle["required_params"] == ["app_name", "qps_limit"]
            assert throttle["suggested_receipt_path"] == "/traffic/receipts/{request_id}"
            assert throttle["suggested_receipt_field"] == "receipt_id"
            assert throttle["already_published"] is False

            # 3. 1-click propose candidate -> preview -> publish
            r_prop = await client.post(
                f"/api/v1/namespaces/{slug}/actions/propose-candidate",
                json={"asset_id": throttle["asset_id"], "preset": "standard_approval"},
            )
            assert r_prop.status_code == 201, r_prop.text
            cs_id = r_prop.json()["changeset_id"]

            r_detail = await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_id}")
            item_id = r_detail.json()["items"][0]["id"]
            r_dec = await client.patch(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/items/{item_id}",
                json={"decision_status": "approved"},
            )
            assert r_dec.status_code == 200, r_dec.text

            r_prev = await client.post(f"/api/v1/namespaces/{slug}/changesets/{cs_id}/preview")
            assert r_prev.status_code == 200, r_prev.text
            digest = r_prev.json().get("digest") or r_prev.json().get("preview_digest")

            r_pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"preview_digest": digest},
            )
            assert r_pub.status_code == 200, r_pub.text

            # Candidate should now be marked already_published=True
            r_cands2 = await client.get(f"/api/v1/namespaces/{slug}/actions/candidates")
            throttle2 = next(c for c in r_cands2.json() if c["suggested_name"] == "throttle_traffic")
            assert throttle2["already_published"] is True

            # 4. Verify external Coding Agent can propose entity_kind="action" into P0 human review and publish
            drain = next(c for c in cands if c["suggested_name"] == "drain_node")
            r_agent = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/propose",
                json={
                    "ontology_slug": "manual",
                    "title": "Agent mined drain_node action",
                    "agent_name": "antigravity",
                    "mining_mode": "agent_l1_l2",
                    "items": [
                        {
                            "entity_kind": "action",
                            "operation": "upsert",
                            "domain_tag": "sre",
                            "payload": {
                                "ontology_slug": "manual",
                                "name": "drain_node",
                                "display_name": "摘除异常节点流量",
                                "description": "安全摘除异常节点",
                                "data_source_id": str(src_id),
                                "binding_kind": "api_endpoint",
                                "binding_spec": {"method": "POST", "path": "/nodes/drain"},
                                "input_schema": drain["input_schema"],
                                "policy": {
                                    "mode": "generic",
                                    "submit_roles": ["steward", "admin"],
                                    "review_roles": ["admin"],
                                    "ttl_minutes": 15,
                                },
                            },
                        }
                    ],
                },
            )
            assert r_agent.status_code == 201, r_agent.text
            body_agent = r_agent.json()
            assert body_agent["items"][0]["triage_bucket"] == "p0_conflict"

            cs_agent_id = body_agent["changeset_id"]
            r_ag_det = await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_agent_id}")
            ag_item_id = r_ag_det.json()["items"][0]["id"]
            assert (
                await client.patch(
                    f"/api/v1/namespaces/{slug}/changesets/{cs_agent_id}/items/{ag_item_id}",
                    json={"decision_status": "approved"},
                )
            ).status_code == 200
            ag_prev = await client.post(f"/api/v1/namespaces/{slug}/changesets/{cs_agent_id}/preview")
            assert ag_prev.status_code == 200, ag_prev.text
            ag_digest = ag_prev.json().get("digest") or ag_prev.json().get("preview_digest")
            ag_pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_agent_id}/publish",
                json={"preview_digest": ag_digest},
            )
            assert ag_pub.status_code == 200, ag_pub.text

            # Both actions are now published!
            r_acts = await client.get(f"/api/v1/namespaces/{slug}/actions")
            names = {a["name"] for a in r_acts.json() if a["status"] == "published"}
            assert {"throttle_traffic", "drain_node"}.issubset(names)
    finally:
        await dispose_engine()
