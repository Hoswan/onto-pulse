# onto-pulse

**Local-First, Cloud-Agnostic Open-Source Enterprise Ontology Graph Platform for AI Agents.**

`onto-pulse` is a self-hostable, open-source alternative to AWS Context built for B2B enterprise developers. Strictly separating **T-Box** (governed ontology & semantic rules) and **A-Box** (data stays in place — zero ETL copying), it connects relational databases, DuckDB/lakehouse files, enterprise documents, codebases (local or Git URL), **REST/OpenAPI services**, and **External MCP Servers**, runs multi-agent ontology mining with structured `DecisionDossier` provenance, lets humans co-curate via an interactive Function-Calling Q&A Co-pilot, and serves governed context over standard **MCP**.

---

## Architecture & Core Capabilities

1. **Keep-Data-In-Place Multi-Source Connectivity & Federation**:
   - **RDBMS**: PostgreSQL, MySQL/MariaDB, SQLite (schema introspection, bounded Top-K statistical profiling, implicit FK discovery, direct read-only pushdown `SET TRANSACTION READ ONLY` + DuckDB cross-source federation).
   - **DuckDB / Analytical Lake**: `.duckdb`, Parquet, CSV, JSONL zero-copy profiling & cross-source federated SQL.
   - **REST / OpenAPI Services (`rest_api`)**: OpenAPI 3.x / Swagger introspection + read-only GET endpoint grounding & live federated querying (no ETL sync required).
   - **External MCP Servers (`mcp_server`)**: HTTP JSON-RPC 2.0 `tools/list` discovery + safety-guarded read-only tool grounding & live federated invocation (mutating tools blocked by default).
   - **Documents**: Markdown, TXT, PDF, DOCX structure-aware parsing preserving section/page anchors, with browser drag-and-drop upload (`POST /api/v1/sources/upload-docs`) & optional `pgvector` embeddings.
   - **Codebases**: Native C **Tree-sitter** AST parsing (Python, TypeScript/JS, Go, Java) + **SQLGlot** SQL/dbt parsing supporting both local directories and **Git URLs** (`git_url` + optional `branch`/`token`), with exact `repo@sha:path#Lstart-Lend` anchors.
2. **4-Layer Ontology Model + W3C Standards**:
   - Single transactional backbone (**PostgreSQL 17 + `pgvector` + `pg_trgm`**) with `FOR UPDATE SKIP LOCKED` durable job queue (zero Redis/Neo4j/ES sprawl).
   - Lossless **W3C OWL 2 (Turtle) + R2RML + SHACL** export, BYOO Turtle import, and Rust **`pyoxigraph`** syntax validation.
   - Server-derived `is_mapped` trust boundary ensuring Tier-2 execution only targets verified SQL/API/MCP-grounded ontology classes.
3. **Background Multi-Agent Mining + Function-Calling Human-Agent Co-Curation**:
   - Background agents mine silently across DB + API + MCP + Code + Docs, detect **cross-source conflicts** (e.g., undocumented DB enum values, Code vs. PRD contradictions), and persist a structured `DecisionDossier` (`rationale`, `evidences[]`, `alternatives_rejected[]`, `open_questions[]`) for every proposal.
   - Humans review in **Co-Curation Studio** (ReactFlow Graph Canvas + Evidence Drawer + Q&A Co-pilot + Governance Center) with OpenAI Function-Calling live read-only probes across DB/DuckDB/Code/Docs/REST/MCP, conversational Draft patching (`human_pinned` survives future re-mining), and automatic PII redaction before LLM calls.
4. **3-Tier Deterministic MCP Serving, AST SQL Firewall & Feedback Loop**:
   - **Tier 1**: 0-LLM pre-compiled Governed Metrics (ms latency).
   - **Tier 2**: Ontology-guided Keep-Data-In-Place federation across Direct Read-Only PG/MySQL pushdown, DuckDB cross-source SQL, Live REST GET, and Live External MCP Tools.
   - **Tier 3**: Multi-modal Agentic GraphRAG (hybrid `pgvector` + trigram/token + graph traversal + ACL-filtered docs + code symbols) with citations.
   - **SQLGlot AST Firewall**: Strictly read-only `SELECT`, per-grant `table_allowlist`, `column_denylist`, blocking `SELECT *` when columns are denied (allowing `COUNT(*)`).
   - **Self-Learning Feedback Loop & Eval Gate**: `onto_report_trace` mines agent corrections into new CDLC Changesets; assertion-based evaluation tracks regression deltas against baselines.

---

## Quick Start (Turnkey Docker Compose — Recommended)

```bash
# 1. Clone and start all services (PostgreSQL 17 + pgvector, API with auto-migrate, Worker, Nginx Studio)
git clone <your-repo-url> onto-pulse && cd onto-pulse
cp .env.example .env   # optional: configure ONTOPULSE_LLM_API_KEY or ONTOPULSE_ADMIN_TOKEN
docker compose up -d --build
```

Open **`http://localhost:5173`** (air-gapped friendly — zero external font CDNs, Nginx proxies `/api/` and `/health` automatically):
- Click **「一键加载 OMS 示例并挖掘」** for the instant end-to-end demo; OR
- Click **「+ 新建空间」** → **「+ 添加数据源」** to connect your own PostgreSQL / MySQL / DuckDB / Git URL / Uploaded Docs / REST OpenAPI / External MCP Server (with live **「测试连接」** before saving);
- Open **「治理与配置中心」** to hot-configure LLM/Embedding endpoints, create Grant Profiles & API Keys, manage Tier-1 Metrics, import/export W3C Turtle, and copy Claude Code / Cursor MCP configs in one click.

## Quick Start (Local Source Development)

```bash
# 1. Start PostgreSQL 17 + pgvector
make up-db

# 2. Install backend dependencies & apply database migrations
make setup
make migrate

# 3. Run API server (http://localhost:8000) & background worker
make api
make worker

# 4. Run Co-Curation Studio Web UI (http://localhost:5173)
cd frontend && pnpm install && pnpm dev
```

---

## Connect Claude Code / Cursor via MCP

### Option A: Standard stdio MCP (`ontopulse-mcp`)
```json
{
  "mcpServers": {
    "onto-pulse": {
      "command": "uv",
      "args": ["--directory", "/path/to/onto-pulse/backend", "run", "ontopulse-mcp"]
    }
  }
}
```

### Option B: HTTP JSON-RPC 2.0 MCP Endpoint
`POST http://localhost:5173/api/v1/mcp` (or `http://localhost:8000/api/v1/mcp`) supporting `initialize`, `tools/list`, and `tools/call` across:
- `onto_search`
- `onto_traverse`
- `onto_retrieve`
- `onto_execute_sql`
- `onto_report_trace`

## License

Apache-2.0
