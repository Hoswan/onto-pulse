"""One-command 8-stage E2E demo using simulated PostgreSQL DB + PRD Docs + Python/SQL Codebase."""

import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

BASE = os.environ.get("ONTOPULSE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
DEMO_DIR = Path(__file__).resolve().parent
DOC_FILE = DEMO_DIR / "docs" / "billing_prd.md"
CODE_PATH = os.environ.get("SIM_CODEBASE_PATH", "/workspace/examples/sim_saas_billing/codebase")
PG_URL = os.environ.get(
    "SIM_PG_URL",
    "postgresql+psycopg://ontopulse:ontopulse@postgres:5432/sim_saas_billing",
)


def banner(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def must_ok(resp: httpx.Response, step: str) -> Any:
    if resp.status_code >= 400:
        print(f"[FAIL] {step}: HTTP {resp.status_code}\n{resp.text}", file=sys.stderr)
        sys.exit(1)
    return resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text


def mcp_call(client: httpx.Client, tool_name: str, arguments: dict[str, Any], req_id: int) -> dict[str, Any]:
    resp = client.post(
        f"{BASE}/api/v1/mcp",
        json={"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}},
    )
    body = must_ok(resp, f"MCP {tool_name}")
    if "error" in body:
        return {"_mcp_error": body["error"]}
    return json.loads(body["result"]["content"][0]["text"])


def main() -> None:
    slug = os.environ.get("SIM_NAMESPACE_SLUG", f"sim-saas-{uuid.uuid4().hex[:6]}")
    with httpx.Client(timeout=60.0) as client:
        banner("Step 1. 创建企业业务空间 (Namespace)")
        ns = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces",
                json={
                    "slug": slug,
                    "name": "CloudPulse SaaS 订阅与账单",
                    "description": "模拟企业级 B2B SaaS：PostgreSQL + PRD文档 + Python/SQL代码库",
                    "language": "zh",
                },
            ),
            "create namespace",
        )
        print(f"Namespace created: slug={ns['slug']} id={ns['id']}")

        banner("Step 2. 接入三大模拟数据源 (PostgreSQL + 上传文档 + 代码库)")
        pg_cfg = {"url": PG_URL}
        pg_test = must_ok(
            client.post(f"{BASE}/api/v1/namespaces/{slug}/sources/test-config", json={"kind": "postgres", "config": pg_cfg}),
            "test pg connection",
        )
        print(f"[2a] PostgreSQL 保存前测连: ok={pg_test['ok']} message={pg_test.get('message')}")

        pg_src = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/sources",
                json={"name": "saas-pg-billing", "kind": "postgres", "description": "模拟生产 PostgreSQL 账单库", "config": pg_cfg},
            ),
            "register pg source",
        )
        pg_scan = must_ok(client.post(f"{BASE}/api/v1/namespaces/{slug}/sources/{pg_src['id']}/scan"), "scan pg source")
        print(f"[2a] PostgreSQL 扫描完成: assets={pg_scan['assets_upserted']} duration_ms={pg_scan['duration_ms']}")

        with DOC_FILE.open("rb") as fh:
            doc_upload = must_ok(
                client.post(
                    f"{BASE}/api/v1/namespaces/{slug}/sources/upload-docs",
                    data={"name": "saas-prd-docs", "description": "SaaS 订阅与账单 PRD v2.3"},
                    files={"files": ("billing_prd.md", fh, "text/markdown")},
                ),
                "upload docs",
            )
        print(f"[2b] PRD 文档上传扫描完成: files={doc_upload['uploaded_files']} chunks={doc_upload['scan_summary']['chunks_upserted']}")

        code_src = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/sources",
                json={
                    "name": "saas-billing-code",
                    "kind": "codebase",
                    "description": "模拟 Python ORM/Enum 与 SQL 报表代码库",
                    "config": {"path": CODE_PATH, "name": "saas-billing-core"},
                },
            ),
            "register codebase source",
        )
        code_scan = must_ok(client.post(f"{BASE}/api/v1/namespaces/{slug}/sources/{code_src['id']}/scan"), "scan codebase source")
        print(f"[2c] 代码库 AST + SQLGlot 扫描完成: assets={code_scan['assets_upserted']} duration_ms={code_scan['duration_ms']}")

        banner("Step 3. 后台多 Agent 跨源本体挖掘 & 冲突检测")
        cs = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/mining/run",
                json={
                    "ontology_slug": "saas-billing-domain",
                    "ontology_name": "CloudPulse 订阅与账单本体",
                    "prompt": "挖掘客户、订阅合同与账单核心实体，识别隐式外键、软删除规则和跨源状态码冲突。",
                },
            ),
            "run mining",
        )
        cs_id = cs["id"]
        cs_detail = must_ok(client.get(f"{BASE}/api/v1/namespaces/{slug}/changesets/{cs_id}"), "get changeset")
        items = cs_detail["items"]
        conflicts = cs_detail["conflicts"]
        print(f"Draft Changeset: {cs_id} | items={len(items)} conflicts={len(conflicts)}")
        for cf in conflicts:
            print(f"  [P0 CONFLICT {cf.get('conflict_type')}] {cf.get('title')}")

        banner("Step 4. 人机协同 Co-pilot 问答 (Live PG Probe + Batch Confirm)")
        target_item = next((i for i in items if "t_sub_contract" in json.dumps(i, ensure_ascii=False)), items[0])
        turn1 = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/changesets/{cs_id}/chat",
                json={
                    "message": "帮我实时查一下 t_sub_contract 表里 status 字段分布，确认 FROZEN_LEGAL 是不是历史脏数据？",
                    "focus_item_id": target_item["id"],
                },
            ),
            "copilot live probe",
        )
        print(turn1["content"][:600])

        for it in items:
            must_ok(
                client.patch(
                    f"{BASE}/api/v1/namespaces/{slug}/changesets/{cs_id}/items/{it['id']}",
                    json={"decision_status": "approved", "human_pinned": True, "reviewer_note": "经实时探查与架构师确认"},
                ),
                f"approve item {it['id']}",
            )
        print(f"已确认全部 {len(items)} 条提案 (human_pinned=True)。")

        banner("Step 5. CDLC 正式发布 + W3C OWL 2 / R2RML / SHACL 导出")
        pub = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/changesets/{cs_id}/publish",
                json={"author": "enterprise-architect", "release_note": "CloudPulse SaaS 本体 v1 首发"},
            ),
            "publish changeset",
        )
        print(f"发布成功: {json.dumps(pub, ensure_ascii=False)}")

        banner("Step 6. 治理中心：Tier-1 指标 & 列级脱敏 Grant Profile")
        must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/metrics",
                json={
                    "name": "active_mrr_usd",
                    "synonyms": ["有效MRR", "官方MRR", "active mrr", "月经常性收入"],
                    "description": "财务官方口径：仅统计 status = 'ACTIVE' 且 is_deleted = 0 的订阅合同 MRR（美元）",
                    "sql_dialect": "postgres",
                    "sql_expression": "SELECT ROUND(SUM(mrr_cents) / 100.0, 2) AS active_mrr_usd FROM t_sub_contract WHERE status = 'ACTIVE' AND is_deleted = 0",
                    "unit": "USD",
                    "time_grain": "monthly",
                    "publish": True,
                },
            ),
            "create metric",
        )
        grant = must_ok(
            client.post(
                f"{BASE}/api/v1/namespaces/{slug}/grants",
                json={
                    "name": "sales-agent-readonly",
                    "description": "销售 AI Agent：允许查客户与合同，严禁读取 owner_email PII 列",
                    "allowed_tiers": ["tier1", "tier2", "tier3"],
                    "table_allowlist": ["t_ent_account", "t_sub_contract"],
                    "column_denylist": ["owner_email"],
                    "max_rows": 50,
                },
            ),
            "create grant",
        )
        grant_key = grant["api_key"]
        print(f"Grant API Key: {grant_key[:14]}... (allowlist={grant['table_allowlist']}, denylist={grant['column_denylist']})")

        banner("Step 7. MCP 3-Tier 检索 + Keep-Data-In-Place PG 下推 + AST 防火墙拦截")
        s_res = mcp_call(client, "onto_search", {"namespace_slug": slug, "query": "Subscription"}, 10)
        print(f"[7a] onto_search: hits={s_res.get('count')} entities={[e['name'] for e in s_res.get('entities', [])]}")

        t1 = mcp_call(client, "onto_retrieve", {"namespace_slug": slug, "question": "帮我查一下当前官方有效MRR是多少？", "grant_api_key": grant_key}, 11)
        print(f"[7b] Tier-1 指标直出: tier={t1['tier']} llm_calls={t1['llm_calls']} data={t1.get('data')}")

        t2 = mcp_call(
            client,
            "onto_execute_sql",
            {
                "namespace_slug": slug,
                "grant_api_key": grant_key,
                "sql": "SELECT a.tier, c.status, COUNT(*) AS cnt, ROUND(SUM(c.mrr_cents)/100.0, 2) AS mrr_usd FROM t_sub_contract c JOIN t_ent_account a ON c.account_id = a.id WHERE c.is_deleted = 0 AND a.is_deleted = 0 GROUP BY a.tier, c.status ORDER BY mrr_usd DESC",
            },
            12,
        )
        print(f"[7c] Tier-2 PG 直连只读下推: mode={t2.get('execution_mode')} rows={t2.get('row_count')} latency_ms={t2.get('latency_ms')}")

        blocked = mcp_call(
            client,
            "onto_execute_sql",
            {"namespace_slug": slug, "grant_api_key": grant_key, "sql": "SELECT company_name, owner_email FROM t_ent_account"},
            13,
        )
        print(f"[7d] AST 防火墙拦截 PII 列查询: blocked={blocked.get('blocked_by_firewall')} error={blocked.get('error')}")

        t3 = mcp_call(
            client,
            "onto_retrieve",
            {"namespace_slug": slug, "question": "VIP 客户 SLA 响应时间和法务冻结开票规则是什么？", "grant_api_key": grant_key},
            14,
        )
        print(f"[7e] Tier-3 GraphRAG: tier={t3['tier']} citations={len(t3.get('citations', []))}")

        banner("Step 8. Trace 反馈自学习闭环")
        mcp_call(
            client,
            "onto_report_trace",
            {
                "namespace_slug": slug,
                "question": "统计全部订阅合同 MRR",
                "answer": "未排除 FROZEN_LEGAL 导致虚高",
                "feedback_signal": "corrected",
                "correction_note": "所有营收报表默认必须排除 status = 'FROZEN_LEGAL'",
                "agent_name": "sales-copilot",
            },
            15,
        )
        fb = must_ok(client.post(f"{BASE}/api/v1/namespaces/{slug}/traces/mine", json={"ontology_slug": "saas-billing-domain"}), "mine feedback")
        print(f"[8] 反馈挖掘生成新 Draft Changeset: {json.dumps(fb, ensure_ascii=False)}")

        banner(f"DONE! 打开 http://localhost:5173 并在左上角切换到空间: {slug}")


if __name__ == "__main__":
    main()
