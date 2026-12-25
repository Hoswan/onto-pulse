# onto-pulse

<p align="center">
  <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
</p>

**An open-source enterprise ontology platform where business teams and AI Agents query live data, verify business rules, follow operational playbooks, and execute governed actions from a single source of truth.**

onto-pulse connects databases, data lakes, REST APIs, MCP servers, source code, and business documents without copying raw data into a warehouse. Teams mine domain models, resolve conflicts with evidence, publish versioned ontologies behind Savepoint preview gates, and serve both human decision-makers and AI Agents through a unified Studio, CLI, and MCP interface.

[Quick Start](#quick-start) · [Core Capabilities](#core-capabilities) · [Architecture](#architecture) · [CLI & MCP](#cli--mcp) · [AdventureWorks](#manufacturing-walkthrough) · [Documentation](docs/README.md) · [Development](#development--deployment)

| Object types grouped by view | Trace an incident to orders and owners |
| --- | --- |
| [![Workspace overview](docs/images/company-map.png)](docs/images/company-map.png) | [![Investigation](docs/images/quality-trace.png)](docs/images/quality-trace.png) |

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

### For Human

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

   To explore immediately, skip to the [manufacturing walkthrough](#manufacturing-walkthrough). The next steps connect your own data and agents.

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
   Ask questions in **Ask**, inspect lineage & Wikis in **Ontology Graph**, or query from your terminal:
   ```bash
   ontopulse schema discover --compact
   ontopulse schema views --compact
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

### For Agent

First, paste the onboarding prompt into **Antigravity**, **Claude Code**, **Codex**, **Cursor**, or **OpenCode**:

```text
Help me set up onto-pulse from https://github.com/Hoswan/onto-pulse:
Clone the repository (if not already local), start the local services, install the `ontopulse` CLI, run `ontopulse setup` to configure my workspace and sync the `onto-consume`, `onto-mine`, and `onto-eval` skills, and read `AGENTS.md`. Report back once ready — do not run mining or write actions until I ask.
```

Then pick a prompt based on what you want to do:

- **Mine / Update Ontology (`onto-mine`, L1 + L2)**:
  > `Use the onto-mine skill to run full L1 + L2 mining on workspace <slug>, submit one unified proposal to Review Workbench, and list any P0 conflicts for me to resolve.`
- **Query, Investigate & Act (`onto-consume`)**:
  > `Use the onto-consume skill on workspace <slug> to answer "<your business question or investigation>" with live evidence. Preview any write action and wait for my confirmation before executing.`
- **Evaluate & Repair (`onto-eval`)**:
  > `Use the onto-eval skill on workspace <slug> to run regression evaluation and semantic review, diagnose any failures, and submit a minimal fix proposal.`

*(Agents opening the repository automatically read [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) for the full command protocol.)*

---

## Manufacturing walkthrough

**Which orders need both quality and finance review?** Four orders in the AdventureWorks sample appear on both lists, with USD 37,136.51 outstanding. This warrants joint review. The data cannot establish defects or the cause of late payment. [Read the investigation](examples/adventure_works/mined/findings.md).

1. Select **Open sample workspace**. Studio scans a Microsoft AdventureWorks extract with simulated operations, checks the current schema and imports the [ontology proposal](examples/adventure_works/mined/proposal.json) generated through `onto-mine`. The proposal goes through standard validation and review. Opening the sample requires no model.
2. Inspect the draft. The scan found 66 object types, 288 fields and 113 relationships. Using four SQL files and three manuals, the agent identified the domains, described the relationships and proposed nine metrics and three read-only operators. Select **Review release**, review each flagged item, then **Preview release** and publish.
3. Open **Ontology Graph → Overview** to see all visible object types grouped by view. Links stay hidden until you select a type. Select [Sales Order](docs/images/object-selection.png) to see its nine direct relationships across views. Select it again or click the background to clear the selection. In **Knowledge**, open the [Sales Order Wiki](examples/adventure_works/mined/sales-order.md) to see which records establish delivery and payment. Use **Find a path** in the graph to trace [a payment to a service ticket via a shipment](docs/images/relation-path.png). The path connects object types. Query the records to verify a specific order.
4. In **Ontology Graph → Queries**, select an operator and choose **Use example values → Run query**. [Quality review](docs/images/quality-trace.png) returns 699 lines across four pages. [Finance](docs/images/receivables.png) finds 18 invoices. [Operations](docs/images/technical-impact.png) identifies 12 orders delayed during an incident. **Evaluation** checks nine metrics and 35 relationship assertions.
5. To run your own agent, select **Create from sample data** in the workspace menu. In **Ontology mining**, configure a runtime, select sources and start mining. This imports only raw data, code and documents. [See data sources and verification steps](examples/adventure_works/README.md).

Five sample articles are available in Chinese. [Sales orders](examples/adventure_works/mined/sales-order.md) trace purchases through delivery. [Invoices](examples/adventure_works/mined/invoice.md) explain the outstanding balance. [Quality cases](examples/adventure_works/mined/quality-case.md) and [work orders](examples/adventure_works/mined/work-order.md) show the limits of batch traceability. [Incidents](examples/adventure_works/mined/incident.md) explain why delayed synchronization does not prove order loss.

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
    Studio["Studio Web UI\nAsk · Graph · Playbooks · Inbox"]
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
| List custom views | `ontopulse schema views` | `onto_schema_discover` → `views` |
| Discover objects, operators & metrics | `ontopulse schema discover [--domain <name>] [--view <slug>]` | `onto_schema_discover` |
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

## Verify AdventureWorks with the CLI

Run from the repository root and set `ws` to your published sample slug. The last command compares the five published articles with the captured proposal, reads all query pages through the CLI and checks line items, owners and overlapping orders against the CSV files.

```bash
ws=adventure-works
ontopulse --workspace "$ws" schema discover --json
ontopulse --workspace "$ws" schema wiki SalesOrder --json
ontopulse --workspace "$ws" resolve "质量核查客户数是多少？" --compact
ontopulse --workspace "$ws" query operator QualityCase.trace_exposure --case_code SIM-0524 --limit 200 --json
ontopulse --workspace "$ws" query operator Invoice.review_overdue --as_of_date 2024-07-31 --region France --json
ontopulse --workspace "$ws" query operator Incident.trace_impact --incident_code OPS-010 --json
ontopulse --workspace "$ws" eval run --failed-only --json
ontopulse --workspace "$ws" eval semantic-review --json
python3 examples/adventure_works/verify.py --workspace "$ws"
```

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
