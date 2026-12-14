"""End-to-end tests for Agent automatic metric mining, cross-source metric conflict detection, auto-publishing, and Living Ontology Graph pulse."""

import sqlite3
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.core.database import dispose_engine
from ontopulse.main import app
from ontopulse.models.enums import DataSourceKind


def _seed_billing_sqlite(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE t_ent_account (
            id INTEGER PRIMARY KEY,
            account_code TEXT NOT NULL,
            company_name TEXT NOT NULL,
            tier TEXT NOT NULL,
            owner_email TEXT NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE t_sub_contract (
            id INTEGER PRIMARY KEY,
            account_id INTEGER NOT NULL,
            plan_code TEXT NOT NULL,
            mrr_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO t_ent_account VALUES
            (1, 'ACC-1', 'Apex Robotics', 'VIP', 'cfo@apex.example.com', 0),
            (2, 'ACC-2', 'Northstar', 'ENT', 'ops@northstar.example.com', 0),
            (3, 'ACC-3', 'BrightLeaf', 'SMB', 'admin@brightleaf.example.com', 0),
            (4, 'ACC-9', 'Archived Corp', 'SMB', 'old@archived.example.com', 1);
        INSERT INTO t_sub_contract VALUES
            (1, 1, 'ENT_AI', 1200000, 'ACTIVE', 0),
            (2, 2, 'PRO',     450000, 'ACTIVE', 0),
            (3, 3, 'START',    80000, 'PAST_DUE', 0),
            (4, 2, 'TRIAL',   120000, 'TRIAL', 0),
            (5, 4, 'START',    50000, 'ACTIVE', 1);
        """
    )
    conn.commit()
    conn.close()


def _seed_codebase_and_docs(code_dir: Path, docs_dir: Path) -> None:
    (code_dir / "sql").mkdir(parents=True, exist_ok=True)
    (code_dir / "models").mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)

    (code_dir / "sql" / "mrr_report.sql").write_text(
        """
        SELECT
            a.tier,
            c.status,
            COUNT(c.id) AS contract_count,
            ROUND(SUM(c.mrr_cents) / 100.0, 2) AS mrr_usd
        FROM t_sub_contract c
        INNER JOIN t_ent_account a ON c.account_id = a.id
        WHERE c.is_deleted = 0
          AND a.is_deleted = 0
        GROUP BY a.tier, c.status;
        """,
        encoding="utf-8",
    )

    (code_dir / "models" / "billing.py").write_text(
        """
from enum import Enum

class SubscriptionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    TRIAL = "TRIAL"

class EnterpriseAccount:
    __tablename__ = "t_ent_account"
    id: int
    tier: str

class SubscriptionContract:
    __tablename__ = "t_sub_contract"
    id: int
    account_id: int
    mrr_cents: int
    status: SubscriptionStatus

class BillingService:
    def get_recognized_mrr_statuses(self) -> list[str]:
        return [SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value]
""",
        encoding="utf-8",
    )

    (docs_dir / "billing_prd.md").write_text(
        """# CloudPulse 账单规范 (PRD v2.3)

## 1. 核心对象
### 1.1 EnterpriseAccount (企业客户)
对应物理表 `t_ent_account`。

### 1.2 SubscriptionContract (订阅合同)
对应物理表 `t_sub_contract`。

## 2. 财务指标口径规范
### 2.1 Active MRR (有效月经常性收入)
财务官方口径：仅统计 `status = 'ACTIVE'` 且 `is_deleted = 0` 的订阅合同，单位为美元（`mrr_cents / 100.0`）。
逾期 (`PAST_DUE`) 与试用 (`TRIAL`) 合同不计入官方 Active MRR。
""",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_agent_auto_metric_mining_publish_and_living_graph_pulse(tmp_path: Path) -> None:
    db_path = tmp_path / "billing.db"
    code_dir = tmp_path / "codebase"
    docs_dir = tmp_path / "docs"
    _seed_billing_sqlite(db_path)
    _seed_codebase_and_docs(code_dir, docs_dir)
    slug = f"live-metric-{uuid.uuid4().hex[:8]}"

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Create namespace & register DB + Codebase + Docs
            ns = await client.post(
                "/api/v1/namespaces",
                json={"slug": slug, "name": "Live Metric Test", "language": "zh"},
            )
            assert ns.status_code == 201

            s_db = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "billing-db",
                    "kind": DataSourceKind.SQLITE,
                    "description": "Billing DB",
                    "config": {"path": str(db_path)},
                },
            )
            s_code = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "billing-code",
                    "kind": DataSourceKind.CODEBASE,
                    "description": "Billing Code + SQL",
                    "config": {"path": str(code_dir), "name": "billing-code"},
                },
            )
            s_docs = await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "billing-prd",
                    "kind": DataSourceKind.DOCUMENTS,
                    "description": "Billing PRD",
                    "config": {"path": str(docs_dir)},
                },
            )
            assert s_db.status_code == 201
            assert s_code.status_code == 201
            assert s_docs.status_code == 201

            for src_id in (s_db.json()["id"], s_code.json()["id"], s_docs.json()["id"]):
                sc = await client.post(f"/api/v1/namespaces/{slug}/sources/{src_id}/scan")
                assert sc.status_code == 200

            # 2. Run Multi-Agent Mining -> verify automatic metric proposals & Code vs. PRD metric conflict
            mine = await client.post(
                f"/api/v1/namespaces/{slug}/mining/run",
                json={"ontology_slug": "billing-domain", "ontology_name": "SaaS 账单本体"},
            )
            assert mine.status_code == 200
            cs_id = mine.json()["id"]
            assert mine.json()["summary_json"]["metrics_mined"] >= 2

            detail = (await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_id}")).json()
            metric_items = [it for it in detail["items"] if it["entity_kind"] == "metric"]
            metric_names = {it["payload_json"]["name"] for it in metric_items}
            assert "active_mrr_usd" in metric_names
            assert "contract_count" in metric_names

            mrr_item = next(
                it for it in metric_items if it["payload_json"]["name"] == "active_mrr_usd"
            )
            assert "SubscriptionContract" in mrr_item["payload_json"]["dependent_classes"]
            assert "status = 'ACTIVE'" in mrr_item["payload_json"]["sql_expression"]
            assert mrr_item["payload_json"]["unit"] == "USD"

            # Verify P0 Cross-Source Metric Definition Conflict detected
            conflict_titles = [c["title"] for c in detail["conflicts"]]
            assert any("指标口径冲突" in t and "MRR" in t for t in conflict_titles)

            # 3. Publish Changeset -> metrics are automatically published into Tier 1 (ZERO manual entry!)
            review = f"/api/v1/namespaces/{slug}/changesets/{cs_id}"
            blocked = await client.post(review + "/publish", json={"approve_all_pending": True})
            assert blocked.status_code == 409
            for decision in (await client.get(review)).json()["items"]:
                if decision["decision_status"] == "pending" and (
                    decision["triage_bucket"] == "p0_conflict"
                    or decision["entity_kind"] == "conflict"
                ):
                    response = await client.patch(
                        review + "/items/" + decision["id"],
                        json={"decision_status": "approved", "human_rationale": "已核对当前口径"},
                    )
                    assert response.status_code == 200, response.text
            pub = await client.post(
                f"/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"auto_approve_p2": True, "approve_all_pending": True},
            )
            assert pub.status_code == 200
            pub_data = pub.json()
            assert pub_data["metrics_published"] >= 2
            assert pub_data["classes_published"] >= 2

            listed_metrics = (await client.get(f"/api/v1/namespaces/{slug}/metrics")).json()
            assert any(m["name"] == "active_mrr_usd" for m in listed_metrics)

            # 4. Verify Tier-1 Retrieval directly reuses the Agent-mined metric with 0 LLM calls
            ask_res = await client.post(
                f"/api/v1/namespaces/{slug}/retrieve/ask",
                json={"question": "当前官方有效MRR是多少？"},
            )
            assert ask_res.status_code == 200
            ask_body = ask_res.json()
            assert ask_body["tier"] == "tier1_governed_metric"
            assert ask_body["llm_calls"] == 0
            assert ask_body["data"][0]["active_mrr_usd"] == pytest.approx(16500.0)

            # 5. Fetch Living Graph (metadata & Metric -> Class lineage)
            lg = await client.get(f"/api/v1/namespaces/{slug}/live-graph")
            assert lg.status_code == 200
            lg_data = lg.json()
            assert lg_data["pulsed"] is False
            assert lg_data["stats"]["published_classes"] >= 2
            assert lg_data["stats"]["published_metrics"] >= 2
            assert lg_data["stats"]["lineage_edges"] >= 2
            assert any(e["kind"] == "measures" for e in lg_data["edges"])
            assert len(lg_data["timeline"]) >= 1

            sub_cls = next(c for c in lg_data["classes"] if c["name"] == "SubscriptionContract")
            assert any(dm["name"] == "active_mrr_usd" for dm in sub_cls["dependent_metrics"])

            # 6. Trigger Keep-Data-In-Place Live Pulse -> live computed values & live row counts
            pulse = await client.post(f"/api/v1/namespaces/{slug}/live-graph/pulse")
            assert pulse.status_code == 200
            pulse_data = pulse.json()
            assert pulse_data["pulsed"] is True

            mrr_node = next(m for m in pulse_data["metrics"] if m["name"] == "active_mrr_usd")
            assert mrr_node["live_value"] == pytest.approx(16500.0)
            assert mrr_node["unit"] == "USD"
            assert mrr_node["mined_by"] == "agent"

            cnt_node = next(m for m in pulse_data["metrics"] if m["name"] == "contract_count")
            assert cnt_node["live_value"] == 4

            sub_cls_pulsed = next(
                c for c in pulse_data["classes"] if c["name"] == "SubscriptionContract"
            )
            assert sub_cls_pulsed["row_count"] == 5
    finally:
        await dispose_engine()
