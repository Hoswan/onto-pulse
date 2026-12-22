# onto-pulse

<p align="center">
  <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
</p>

**An open-source enterprise ontology platform where business teams and AI Agents query live data, verify business rules, follow operational playbooks, and execute governed actions from a single source of truth.**

onto-pulse connects databases, data lakes, REST APIs, MCP servers, source code, and business documents without copying raw data into a warehouse. Teams mine domain models, resolve conflicts with evidence, publish versioned ontologies behind Savepoint preview gates, and serve both human decision-makers and AI Agents through a unified Studio, CLI, and MCP interface.

[Quick Start](#quick-start) · [Core Capabilities](#core-capabilities) · [Architecture](#architecture) · [CLI & MCP](#cli--mcp) · [Examples](#examples) · [Documentation](docs/README.md) · [Development](#development--deployment)

| Business teams verify numbers in Decision Desk | Modelers trace lineage & Concept Wikis in Ontology Graph |
| --- | --- |
| [![Decision Desk showing governed Net GMV and rule explanation](docs/images/oms-desk.png)](docs/images/oms-desk.png) | [![Ontology Graph showing objects, relations, live metrics, and Concept Wiki](docs/images/oms-graph.png)](docs/images/oms-graph.png) |

---

## Core Capabilities

- **Keep Data In Place**: Read live operational data directly from PostgreSQL, MySQL, SQLite, DuckDB/Parquet, REST APIs (OpenAPI & declarative POST), and MCP servers. Only metadata, mappings, versions, and audit evidence live in the control database.
- **Unified Domain Primitives**:
  - **Objects**: Business entities with schemas, identifiers, PII tags, and multi-source physical groundings.
  - **Executable Relations**: Bidirectional runtime graph traversal (`foreign_key`, bridge tables, and API resolvers) with target filtering.
  - **Read-Only Query Operators**: Parameterized live queries (logs, metrics, code search, diagnostics) attached to objects with declared required input groups and capability probes.
  - **Governed Metrics & Federated Recipes**: Pre-verified read-only SQL metrics and multi-step cross-source execution plans guarded by a SQLGlot AST firewall.
  - **Controlled Write Actions**: Risk-tiered approval workflows, separation of duties (SoD), pre-submit / pre-approve / pre-execute recomputation, idempotent claims, and receipt reconciliation.
- **Playbooks & Concept Wikis**:
  - **Playbooks**: Whole-document operational runbooks and SOPs (never broken into lossy RAG chunks) that guide Agents step by step, plus automatic distillation from successful execution traces.
  - **Concept Wikis**: Human- and Agent-readable Markdown documentation bound to every object, relation, operator, metric, and action — automatically synthesized during mining, reverse-upgraded when new documents arrive, and protected by `human_pinned` locks.
- **Evidence-Driven Governance & Savepoint Publishing**: Automatically detects discrepancies across database samples, code, and documents; enforces human arbitration on P0 conflicts; runs full metrics and evaluation suites inside a database Savepoint preview; and locks releases by SHA-256 digest.
- **Symmetrical CLI, MCP & Auto-Synced Agent Skills**: Progressive-disclosure `ontopulse` CLI and Workspace HTTP / Stdio MCP tools share the exact same grammar. Running `ontopulse setup` automatically syncs local Agent Skills (`onto-consume`, `onto-mine`, `onto-eval`) for Antigravity, Claude Code, Codex, Cursor, and OpenCode.
- **Bring Your Own Agent Runtime (BYO Runtime)**: Delegate ontology mining, semantic review, and evaluation diagnostics to your existing Antigravity, Claude Code, Codex, Cursor, or custom Agent daemon — no vendor-locked LLM loop required.

---

## Quick Start

### For Humans

Get from a fresh clone to a governed, live ontology in 5 steps (requires Git, Docker Compose, and `uv` or Python 3.12+ for the host CLI):

1. **Clone & start local services**:
   ```bash
   git clone https://github.com/Hoswan/onto-pulse.git
   cd onto-pulse
   cp .env.example .env
   docker compose up -d --build --wait
   ```
   Open **onto-pulse Studio** at `http://localhost:5173` (API health: `http://localhost:8000/health`, OpenAPI: `http://localhost:8000/docs`).
   > Default local dev config binds to `127.0.0.1` with anonymous local admin access when `ONTOPULSE_ADMIN_TOKEN` is unset. Never expose dev defaults to untrusted networks; see [SECURITY.md](SECURITY.md) and [Deployment Guide](docs/deployment.md).

2. **Install the CLI & run the unified guided setup**:
   ```bash
   # From this cloned repo (editable install — stays updated on `git pull`)
   ./scripts/install-cli.sh --setup          # or: make install-cli && ontopulse setup

   # Or install globally from GitHub without cloning
   uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"
   ontopulse setup
   ```
   `ontopulse setup` guides you through everything in one pass: server URL & workspace selection, live health check, automatic syncing of `onto-consume` / `onto-mine` (L1+L2) / `onto-eval` Skills into your local Coding Agents, MCP config generation, and local Agent CLI detection.

3. **Connect your Coding Agent & run Full L1 + L2 Mining**:
   ```bash
   ontopulse daemon start
   ```
   In Studio, connect your databases, lakes, REST APIs, codebases, or docs. Once the daemon is online, Studio automatically defaults to **Full Agent Mining (L1 + L2)** (deterministic L1 structural baseline + Agent deep L2 mining for state machines, validation discrepancies, governed KPIs, read-only QueryOperators, Concept Wikis & Playbooks).

4. **Review evidence, preview in Savepoint & publish**:
   Open **Review Workbench** in Studio. Every proposal clearly displays its provenance badge (**`Agent Mining (L1+L2)`** vs **`Structural Pre-Scan Only (L1 · No Agent)`**). Resolve any P0 conflicts, click **Preview Impact**, and click **Confirm Publish**.

5. **Query & verify**:
   Ask questions in **Decision Desk**, inspect lineage & Wikis in **Ontology Graph**, or query from your terminal:
   ```bash
   ontopulse resolve "What is Net GMV?" --compact
   ontopulse schema show Order --hops 1 --compact
   ontopulse query object Order --status:eq PAID --limit 20 --compact
   ontopulse eval run --failed-only --json
   ```
   Run `ontopulse --help` at any time for the complete command guide.

<details>
<summary>Troubleshooting & stopping local services</summary>

- Inspect service status and logs: `docker compose ps` and `docker compose logs --tail=80 postgres api worker web`.
- Customize ports in `.env` (`WEB_PORT=5173`, `API_PORT=8000`, `POSTGRES_PORT=5432`) if ports are already occupied.
- Stop services while preserving volumes: `docker compose down`. Resume later with `docker compose up -d --wait`.

</details>

---

### For Agents

> Copy this prompt to Antigravity, Claude Code, Codex, Cursor, or OpenCode — or simply open this repo (Coding Agents automatically read [AGENTS.md](AGENTS.md) and [CLAUDE.md](CLAUDE.md)).

**1. Bootstrap CLI & Sync Skills (non-interactive):**
```bash
command -v ontopulse || ./scripts/install-cli.sh
ontopulse setup --url http://localhost:8000 --workspace <slug> --non-interactive --json
```

**2. Unified L1 + L2 Ontology Mining (`onto-mine` Skill — do NOT use `POST /mining/run` as full mining):**
```bash
# Stage 1 (L1): 0-LLM deterministic structural baseline (tables, columns, PKs, PII, ORM/FK/business-key relations, P0 enum conflicts)
ontopulse schema discover --json
ontopulse mine baseline --out baseline.json --json

# Stage 2 (L2): inspect baseline.json (`l2_guidance.codebase_sources`, `document_sources`),
# `ontopulse source assets/sample/probe`, and real code/doc files to enrich bilingual descriptions
# and add state-machine/SoD rules, validation conflicts, governed KPI metrics, read-only QueryOperators
# (with sample_params), whole-document Playbooks, and doc-grounded Concept Wikis.

# Stage 3: merge L1 + L2 into ONE proposal.json with `"mining_mode": "agent_l1_l2"`, then dry-run & submit
ontopulse proposal submit --file proposal.json --dry-run --json
ontopulse proposal submit --file proposal.json --json
```

**3. Consume Published Ontology (`onto-consume` Skill — Fast-Path First, Progressive Disclosure):**
```bash
ontopulse resolve "<question>" --compact
ontopulse playbook search "<scenario>" --compact && ontopulse playbook show <slug>
ontopulse schema views --compact && ontopulse schema discover [--view <slug>] --compact
ontopulse schema show <Object> --hops 1 --compact && ontopulse schema wiki <Target>
ontopulse query object <Object> --field:op val --limit 20 --compact
ontopulse query relation <Object> <Relation> --id <val> --compact
ontopulse query operator <Object.op> --param val --compact
ontopulse exec plan <Action> --param val && ontopulse exec run <Action> --param val --note "<reason>"
```

**4. Evaluate & Verify (`onto-eval` Skill):**
```bash
ontopulse eval run --failed-only --json
ontopulse eval semantic-review --json
ontopulse eval grade-trace --file trace_rubric.json [--llm-judge] --json
ontopulse source probe <source_id> --json
```

---

## Built-in Demo: Order Management (`oms-demo`)

Want to explore Studio in 2 minutes before connecting your own data sources or Coding Agent? Use the built-in [Order Management demo](examples/oms_demo) (no external LLM key required):

1. Open Studio (`http://localhost:5173`) and click **Try Order Demo** to create `oms-demo` and scan the sample DuckDB lake, ORM codebase, and PRD docs.
2. In **Ontology Mining**, click **Preview Impact** and resolve the three detected discrepancies:

| Item | Demo Selection | Evidence |
| --- | --- | --- |
| Fulfillment status `9` | Accept suggested definition | Observed in data sample but missing in both code and PRD |
| Fulfillment status `3` | Follow PRD (`Settled`) | [Code](examples/oms_demo/codebase/oms/models.py) marks `Archived`; [PRD](examples/oms_demo/docs/oms_prd_v2.md) defines `Settled` |
| `Fulfillment` sub-order | Accept suggested definition | One `Order` splits into multiple `Fulfillment` rows; GMV aggregates on `Order` |

3. Confirm **2 / 2 checks passed** and previewed Net GMV = **2,620**, then click **Confirm Publish**.
4. Verify via Studio (**Decision Desk**) or container CLI:
   ```bash
   docker compose exec -T api uv run --no-sync ontopulse --workspace oms-demo \
     --compact --fields resolution,data resolve "What is Net GMV?"
   # {"resolution": "metric_hit", "data": [{"net_gmv_cny": 2620.0}]}
   ```

---

## Architecture

```mermaid
flowchart LR
  subgraph Sources["Heterogeneous Sources (Data Stays In Place)"]
    DB["RDBMS (PG / MySQL / SQLite)"]
    Lake["DuckDB / Parquet / CSV"]
    API["REST / OData / POST APIs"]
    MCPIn["External MCP Servers"]
    Docs["Codebases & Business Docs"]
  end

  subgraph Core["onto-pulse Control & Governance Plane"]
    Mine["Unified L1+L2 Mining\n(Baseline Extractor + onto-mine Agent Skill)"]
    Gov["Conflict Review & Savepoint Gate\n(Decision Dossier + Digest Lock)"]
    Model["Published Ontology\nObjects · Relations · Operators\nMetrics · Recipes · Actions\nPlaybooks · Concept Wikis"]
  end

  subgraph Serve["Unified Consumption Plane"]
    Studio["Studio Web UI\nDecision Desk · Graph · Playbooks · Inbox"]
    CLI["ontopulse CLI + Auto-Synced Skills"]
    MCPOut["Workspace HTTP & Stdio MCP"]
  end

  Sources --> Mine --> Gov --> Model
  Model --> Studio
  Model --> CLI
  Model --> MCPOut
```

See the full [Architecture Guide](docs/architecture.md) for details on the execution tiers, SQLGlot AST firewall, capability probing, circuit breakers, and drift detection.

---

## CLI & MCP

`ontopulse` CLI and MCP expose symmetrical progressive-disclosure commands across Setup, Mining, Schema, Query, Playbook, Execution, Evaluation, and Runtime Daemon workflows.

| Task | CLI Command | MCP Tool |
| --- | --- | --- |
| Guided setup & auto-sync Skills | `ontopulse setup` | — |
| L1 baseline extraction (for `onto-mine`) | `ontopulse mine baseline --out baseline.json` | — |
| Direct question / metric fast-path | `ontopulse resolve "<question>"` | `onto_resolve` |
| Browse domain views | `ontopulse schema views` | `onto_schema_views` |
| Discover objects, operators & metrics | `ontopulse schema discover [--view <slug>]` | `onto_schema_discover` |
| Inspect object / operator / relation schema | `ontopulse schema show <Object>` / `schema operator <Obj.op>` | `onto_schema_show` / `onto_schema_operator` |
| Read full Concept Wiki | `ontopulse schema wiki <name> [--kind <kind>]` | `onto_schema_wiki` |
| Query object instances (11 filter operators) | `ontopulse query object <Object> --field:op val` | `onto_query_object` |
| Traverse runtime relation instances | `ontopulse query relation <Object> <Rel> --id <val>` | `onto_query_relation` |
| Invoke read-only query operator | `ontopulse query operator <Object.op> --param val` | `onto_query_operator` |
| Search & read whole-document Playbooks | `ontopulse playbook search "<query>"` / `playbook show <slug>` | `onto_playbook_search` / `onto_playbook_show` |
| Preview, submit & reconcile write actions | `ontopulse exec plan\|run\|reconcile <Action>` | `onto_action_request` |
| Connect local Coding Agent runtime | `ontopulse daemon start` | — |

Full reference: [CLI & MCP Reference](docs/cli-and-mcp.md) and [Agent Integration Guide](docs/agent-integration.md).

---

## Examples

| Example | Scenario | Key Capabilities Demonstrated |
| --- | --- | --- |
| [Order Management (`examples/oms_demo`)](examples/oms_demo) | Net GMV & order reconciliation | 3-way conflict detection (DB/Code/PRD), Savepoint preview, Decision Desk |
| [Cold-Chain Recall (`examples/cold_chain`)](examples/cold_chain/README.md) | Cross-source compensation & payout | PG + Parquet + REST + MCP federated recipe, 2-level SoD approval, receipt reconciliation |
| [Alert Root-Cause Analysis (`examples/alert_rca`)](examples/alert_rca) | Multi-hop SRE incident investigation | Semantic Views, bidirectional relation traversal, read-only log operators, structured errors, Playbooks, generic throttling action |
| [SaaS Billing (`examples/sim_saas_billing`)](examples/sim_saas_billing) | Subscription & billing governance | Multi-source schema induction & metric governance |

---

## Documentation

Browse the complete bilingual documentation index in **[docs/README.md](docs/README.md)** (or **[docs/zh-CN/README.md](docs/zh-CN/README.md)**):

- [Architecture & Domain Model](docs/architecture.md) ([中文](docs/zh-CN/architecture.md))
- [CLI & MCP Command Reference](docs/cli-and-mcp.md) ([中文](docs/zh-CN/cli-and-mcp.md))
- [Playbooks & Concept Wikis Guide](docs/playbooks-and-wikis.md) ([中文](docs/zh-CN/playbooks-and-wikis.md))
- [Agent & Runtime Integration (Codex / Claude Code / Antigravity / MCP)](docs/agent-integration.md) ([中文](docs/zh-CN/agent-integration.md))
- [Production Deployment & Operations](docs/deployment.md) ([中文](docs/zh-CN/deployment.md))
- [Decision Workflows & Governance](docs/decision-workflows.md)
- [Controlled Actions, Approvals & Reconciliation](docs/decision-actions.md)
- [CHANGELOG](CHANGELOG.md) · [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CODE OF CONDUCT](CODE_OF_CONDUCT.md)

---

## Development & Deployment

- **Local Development**: Requires Python 3.12, `uv`, Node.js 22, `pnpm` 10, and PostgreSQL 17 (with `pgvector` and `pg_trgm`).
  ```bash
  make up-db
  make setup
  make migrate
  # In separate terminals:
  make api
  make worker
  make web
  ```
- **Quality Checks**: `make lint`, `make typecheck`, and `make test`.
- **Production Hardening**: Always enable authentication (`ONTOPULSE_ENV=production`, strong `ONTOPULSE_SECRET_KEY`, `ONTOPULSE_ADMIN_TOKEN`), TLS, least-privilege read-only source credentials, and regular backups. See [Deployment Guide](docs/deployment.md) and [SECURITY.md](SECURITY.md).

## License

Licensed under the [Apache License 2.0](LICENSE).
