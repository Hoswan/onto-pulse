"""End-to-end integration tests against live PostgreSQL 17 + pgvector and FastAPI."""

import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.core.database import dispose_engine
from ontopulse.main import app
from ontopulse.worker.runner import process_one_job

EXAMPLES_ROOT = Path(__file__).resolve().parents[2] / "examples" / "oms_demo"


@pytest.mark.asyncio
async def test_full_phase1_e2e_workflow() -> None:
    ns_slug = f"oms-e2e-{uuid.uuid4().hex[:8]}"

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Health check verifies live PostgreSQL connectivity
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            # 2. Create namespace -> 3 built-in starter ontologies auto-seeded
            resp = await client.post(
                "/api/v1/namespaces",
                json={"slug": ns_slug, "name": "OMS E2E Test", "language": "zh"},
            )
            assert resp.status_code == 201, resp.text

            ontos_resp = await client.get(f"/api/v1/namespaces/{ns_slug}/ontologies")
            assert ontos_resp.status_code == 200
            onto_slugs = {o["slug"] for o in ontos_resp.json()}
            assert onto_slugs == {"core-business-process", "core-data", "core-enterprise"}

            # 3. Export built-in ontology as valid W3C OWL 2 Turtle + SHACL (verified via pyoxigraph)
            w3c_resp = await client.get(
                f"/api/v1/namespaces/{ns_slug}/ontologies/core-data/export/w3c"
            )
            assert w3c_resp.status_code == 200, w3c_resp.text
            w3c_data = w3c_resp.json()
            assert w3c_data["validation"]["valid"] is True
            assert "owl:Class" in w3c_data["owl_turtle"]
            assert "sh:NodeShape" in w3c_data["shacl_turtle"]

            # 4. Register & synchronously scan DuckDB lake source
            duck_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "oms-lake",
                    "kind": "duckdb",
                    "config": {"path": str(EXAMPLES_ROOT / "lake")},
                },
            )
            assert duck_src.status_code == 201, duck_src.text
            duck_id = duck_src.json()["id"]

            test_res = await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{duck_id}/test")
            assert test_res.status_code == 200
            assert test_res.json()["ok"] is True

            scan_res = await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{duck_id}/scan")
            assert scan_res.status_code == 200, scan_res.text
            assert scan_res.json()["assets_upserted"] >= 15
            assert scan_res.json()["implicit_fks_found"] >= 1

            # 5. Register & scan Codebase asynchronously via PostgreSQL SKIP LOCKED background worker
            code_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "oms-code",
                    "kind": "codebase",
                    "config": {"path": str(EXAMPLES_ROOT / "codebase"), "name": "oms-repo"},
                },
            )
            assert code_src.status_code == 201, code_src.text
            code_id = code_src.json()["id"]

            job_resp = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources/{code_id}/scan",
                params={"async_job": "true"},
            )
            assert job_resp.status_code == 200, job_resp.text
            job_id = job_resp.json()["id"]
            assert job_resp.json()["status"] == "queued"

            # Run worker once to claim and execute the queued job
            did_work = await process_one_job("test-worker", job_id_filter=uuid.UUID(job_id))
            assert did_work is True

            job_done = await client.get(f"/api/v1/namespaces/{ns_slug}/jobs/{job_id}")
            assert job_done.status_code == 200
            assert job_done.json()["status"] == "completed"
            assert job_done.json()["progress_pct"] == 100

            # Verify extracted ORM / Enum / SQL assets persisted in PostgreSQL
            assets_resp = await client.get(f"/api/v1/namespaces/{ns_slug}/sources/{code_id}/assets")
            assert assets_resp.status_code == 200
            asset_kinds = {a["kind"] for a in assets_resp.json()}
            assert {"orm_model", "code_enum", "sql_model", "service_rule"}.issubset(asset_kinds)

            # 6. Register & scan Documents source + run live read-only probe
            doc_src = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources",
                json={
                    "name": "oms-docs",
                    "kind": "documents",
                    "config": {"path": str(EXAMPLES_ROOT / "docs")},
                },
            )
            assert doc_src.status_code == 201
            doc_id = doc_src.json()["id"]

            doc_scan = await client.post(f"/api/v1/namespaces/{ns_slug}/sources/{doc_id}/scan")
            assert doc_scan.status_code == 200
            assert doc_scan.json()["chunks_upserted"] >= 2

            probe_resp = await client.post(
                f"/api/v1/namespaces/{ns_slug}/sources/{duck_id}/probe",
                json={
                    "action": "value_distribution",
                    "params": {"table": "t_ord_sub", "column": "status"},
                },
            )
            assert probe_resp.status_code == 200
            assert probe_resp.json()["ok"] is True
            assert any(r["value"] == "9" for r in probe_resp.json()["data"])
    finally:
        await dispose_engine()
