"""End-to-end tests for zero-config automatic incremental sync, semantic diffing, auto-drift draft generation, and optional webhook."""

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.main import app
from ontopulse.models.enums import ChangesetOrigin, DataSourceKind
from ontopulse.models.orm import Changeset, DataSource
from ontopulse.worker.runner import process_one_job
from ontopulse.worker.scheduler import enqueue_due_source_scans


def _init_sqlite_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE t_orders (
            id INTEGER PRIMARY KEY,
            order_no TEXT NOT NULL,
            status TEXT NOT NULL
        );
        INSERT INTO t_orders VALUES (1, 'ORD-1', 'PAID');
        INSERT INTO t_orders VALUES (2, 'ORD-2', 'SHIPPED');
        """
    )
    conn.commit()
    conn.close()


@pytest.mark.asyncio
async def test_zero_config_auto_incremental_sync_and_drift_draft(tmp_path: Path) -> None:
    db_path = tmp_path / "live_erp.db"
    _init_sqlite_db(db_path)
    slug = f"auto-sync-{uuid.uuid4().hex[:8]}"

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Create namespace & register SQLite source with ZERO schedule config
            ns_resp = await client.post(
                "/api/v1/namespaces",
                json={"slug": slug, "name": "Auto Sync Test", "language": "zh"},
            )
            assert ns_resp.status_code == 201
            ns_id = uuid.UUID(ns_resp.json()["id"])

            src_resp = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "erp-sqlite",
                    "kind": DataSourceKind.SQLITE,
                    "description": "Live ERP DB",
                    "config": {"path": str(db_path)},
                },
            )
            assert src_resp.status_code == 201
            src_data = src_resp.json()
            source_id = uuid.UUID(src_data["id"])

            # Zero-config smart default for SQLite: auto_sync_enabled=True, 5 min interval, auto_mine_on_drift=True
            assert src_data["auto_sync_enabled"] is True
            assert src_data["sync_interval_minutes"] == 5
            assert src_data["auto_mine_on_drift"] is True
            assert src_data["next_sync_at"] is not None

            # Initial scan + initial mining + publish v1
            scan1 = await client.post(f"/api/v1/namespaces/{slug}/sources/{source_id}/scan")
            assert scan1.status_code == 200
            assert scan1.json()["has_meaningful_changes"] is False

            mine1 = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "erp-domain", "ontology_name": "ERP 领域本体"},
            )
            assert mine1.status_code == 200
            cs1_id = mine1.json()["id"]

            pub1 = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs1_id}/publish",
                json={"approve_all_pending": True},
            )
            assert pub1.status_code == 200
            assert pub1.json()["classes_published"] >= 1

            # 2. Insert a routine row with EXISTING status -> should NOT trigger false drift!
            conn = sqlite3.connect(db_path)
            conn.execute("INSERT INTO t_orders VALUES (3, 'ORD-3', 'PAID')")
            conn.commit()
            conn.close()

            # Simulate timer reaching next_sync_at and run worker scheduler + job
            factory = get_session_factory()
            async with factory() as session:
                src_row = await session.get(DataSource, source_id)
                assert src_row is not None
                src_row.next_sync_at = datetime.now(UTC) - timedelta(minutes=1)
                await session.commit()

            async with factory() as session:
                enqueued = await enqueue_due_source_scans(session, namespace_id=ns_id)
                await session.commit()
            assert len(enqueued) == 1
            assert str(enqueued[0].payload_json.get("data_source_id")) == str(source_id)

            while await process_one_job("test-worker-1"):
                pass

            cs_list_after_row = (await client.get(f"/api/v1/namespaces/{slug}/changesets")).json()
            assert len(cs_list_after_row) == 1  # Zero spurious drafts on routine business row insert!

            # 3. Now perform a REAL upstream schema change (new table t_refund_ticket + new status value)
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                INSERT INTO t_orders VALUES (4, 'ORD-4', 'DISPUTED');
                CREATE TABLE t_refund_ticket (
                    id INTEGER PRIMARY KEY,
                    order_id INTEGER NOT NULL,
                    reason TEXT NOT NULL
                );
                INSERT INTO t_refund_ticket VALUES (1, 4, 'damaged');
                """
            )
            conn.commit()
            conn.close()

            # Expire next_sync_at again and let background worker auto-poll & auto-generate Draft Changeset
            async with factory() as session:
                src_row = await session.get(DataSource, source_id)
                assert src_row is not None
                src_row.next_sync_at = datetime.now(UTC) - timedelta(minutes=1)
                await session.commit()

            async with factory() as session:
                enqueued2 = await enqueue_due_source_scans(session, namespace_id=ns_id)
                await session.commit()
            assert len(enqueued2) == 1

            while await process_one_job("test-worker-1"):
                pass

            # Verify an automatic drift_reinduce Draft Changeset was generated with ZERO manual trigger!
            cs_list_after_drift = (await client.get(f"/api/v1/namespaces/{slug}/changesets")).json()
            auto_drafts = [c for c in cs_list_after_drift if c["origin"] == ChangesetOrigin.DRIFT_REINDUCE]
            assert len(auto_drafts) == 1
            assert "自动增量提案" in auto_drafts[0]["title"]
            assert auto_drafts[0]["summary_json"]["trigger_source"] == "erp-sqlite"

            # 4. Run another scheduled poll with NO further changes -> must NOT duplicate the draft
            async with factory() as session:
                src_row = await session.get(DataSource, source_id)
                assert src_row is not None
                src_row.next_sync_at = datetime.now(UTC) - timedelta(minutes=1)
                await session.commit()
            async with factory() as session:
                await enqueue_due_source_scans(session, namespace_id=ns_id)
                await session.commit()
            while await process_one_job("test-worker-1"):
                pass

            async with factory() as session:
                open_auto = (
                    await session.scalars(
                        select(Changeset).where(
                            Changeset.namespace_id == ns_id,
                            Changeset.origin == ChangesetOrigin.DRIFT_REINDUCE,
                        )
                    )
                ).all()
            assert len(open_auto) == 1

            # 5. Test one-click schedule PATCH + optional single-URL Webhook
            patch_resp = await client.patch(
                f"/api/v1/namespaces/{slug}/sources/{source_id}/schedule",
                json={"sync_interval_minutes": 15, "auto_sync_enabled": True},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["sync_interval_minutes"] == 15

            wh_resp = await client.post(
                f"/api/v1/namespaces/{slug}/sources/webhook",
                json={"source_name": "erp-sqlite"},
            )
            assert wh_resp.status_code == 202
            assert wh_resp.json()["enqueued"] == 1
            assert wh_resp.json()["matched_sources"] == ["erp-sqlite"]
    finally:
        await dispose_engine()
