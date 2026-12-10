# onto-pulse

**Local-First, Cloud-Agnostic Open-Source Enterprise Ontology Graph Platform for AI Agents.**

`onto-pulse` is a self-hostable, open-source alternative to AWS Context built for B2B enterprise developers. Connect relational databases, DuckDB/lakehouse files, enterprise documents, and codebases in place (zero data movement), run multi-agent ontology mining with structured `DecisionDossier` provenance, co-curate the ontology with an interactive Q&A Co-pilot, and serve governed context over standard **MCP**.

---

## Architecture & Core Capabilities

1. **Zero-Copy Multi-Source Connectivity**:
   - **RDBMS**: PostgreSQL, MySQL/MariaDB, SQLite (schema introspection, bounded Top-K statistical profiling, implicit FK discovery).
   - **DuckDB / Analytical Lake**: `.duckdb`, Parquet, CSV, JSONL zero-copy profiling & cross-source federated SQL.
   - **Documents**: Markdown, TXT, PDF, DOCX structure-aware parsing preserving section/page evidence anchors.
   - **Codebases**: Native C **Tree-sitter** AST parsing (Python, TypeScript/JS, Go, Java) + **SQLGlot** SQL/dbt parsing extracting ORM models, status enums, business services, JOIN paths, and default WHERE filters with exact `repo@sha:path#Lstart-Lend` anchors.
2. **4-Layer Ontology Model + W3C Standards**:
   - Single transactional backbone (**PostgreSQL 17 + `pgvector` + `pg_trgm`**) with `FOR UPDATE SKIP LOCKED` durable job queue (zero Redis/Neo4j/ES sprawl).
   - Lossless **W3C OWL 2 (Turtle) + R2RML + SHACL** export, BYOO Turtle import, and Rust **`pyoxigraph`** syntax validation.
   - Server-derived `is_mapped` trust boundary ensuring Tier-2 SQL generation only targets verified SQL-backed ontology classes.
3. **Background Multi-Agent Mining + Evidence-Backed Human-Agent Co-Curation**:
   - Background agents mine silently across DB + Code + Docs, detect **cross-source conflicts** (e.g., undocumented DB enum values, Code vs. PRD contradictions), and persist a structured `DecisionDossier` (`rationale`, `evidences[]`, `alternatives_rejected[]`, `open_questions[]`) for every proposal.
   - Humans review in **Co-Curation Studio** (ReactFlow Graph Canvas + Evidence Drawer + Q&A Co-pilot) with on-demand **live read-only probing** and conversational Draft patching (`human_pinned` survives future re-mining).
4. **3-Tier Deterministic MCP Serving, AST SQL Firewall & Feedback Loop**:
   - **Tier 1**: 0-LLM pre-compiled Governed Metrics (ms latency).
   - **Tier 2**: Ontology-guided read-only SQL over DuckDB federation.
   - **Tier 3**: Multi-modal Agentic GraphRAG (graph traversal + ACL-filtered docs + code symbols) with citations.
   - **SQLGlot AST Firewall**: Strictly read-only `SELECT`, per-grant `table_allowlist`, `column_denylist`, blocking `SELECT *` when columns are denied (allowing `COUNT(*)`).
   - **Self-Learning Feedback Loop & Eval Gate**: `onto_report_trace` mines agent corrections into new CDLC Changesets; assertion-based evaluation tracks regression deltas against baselines.

---

## Quick Start (Local Development)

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

Open `http://localhost:5173` and click **「一键加载 OMS 示例并挖掘」** to experience the full end-to-end flow immediately (including cross-source conflict detection, live read-only DuckDB probing in Co-pilot chat, CDLC publishing, W3C export, 3-tier retrieval, and regression evaluation).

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
`POST http://localhost:8000/api/v1/mcp` supporting `initialize`, `tools/list`, and `tools/call` across:
- `onto_search`
- `onto_traverse`
- `onto_retrieve`
- `onto_execute_sql`
- `onto_report_trace`

## License

Apache-2.0
