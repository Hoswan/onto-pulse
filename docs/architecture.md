# Architecture & Domain Model

<p><strong>English</strong> | <a href="zh-CN/architecture.md">简体中文</a></p>

## 1. Design Philosophy

onto-pulse is built around five core engineering principles:

1. **Keep Data In Place**: Raw business data stays in its source databases, data lakes, APIs, and MCP services. onto-pulse stores semantic models, physical groundings, governance evidence, and audit trails in its PostgreSQL control database.
2. **Single Source of Truth for Humans & Agents**: Business users in Decision Desk and AI Agents via CLI or MCP execute the exact same published definitions, metrics, operators, and guardrails.
3. **Evidence-Driven Governance**: Conflicts across database samples, application code, and business specifications are surfaced with concrete anchors and resolved before publication.
4. **Progressive Disclosure**: Agents start from high-level domain views or direct `resolve` fast-paths, and drill down into schemas, Concept Wikis, Playbooks, instances, relations, and operators only when needed.
5. **Safe-by-Default Execution**: Read-only queries are protected by a SQLGlot AST firewall and PII masking; external writes require explicit authorization, risk-tiered approval, recomputation, idempotent claims, and receipt reconciliation.

---

## 2. Unified Domain Model

onto-pulse models a business domain with **four core executable primitives**, **two analytical constructs**, and **two structured knowledge assets**:

| Category | Primitive | Role |
| --- | --- | --- |
| **Core Primitives** | **Object (`OntologyClass`)** | A business entity (e.g., `Order`, `ServiceApp`, `DbTable`) with typed properties, `identifier_field`, PII flags, aliases, and physical groundings. |
| | **Executable Relation (`OntologyRelation`)** | A directional, traversable link between objects supporting `foreign_key`, `bridge_class` (M:N join table), and `api_resolver` (remote adjacency API) in both `outgoing` and `incoming` directions. |
| | **Read-Only Query Operator (`QueryOperator`)** | A parameterized live read operation attached to an object (e.g., `ServiceApp.search_logs`, `ServiceApp.search_code`) backed by REST GET/POST, MCP tools, or SQL templates, with explicit `required_inputs` / `required_input_groups` contracts. |
| | **Controlled Write Action (`ActionDefinition`)** | A governed write operation supporting both financial batch reconciliation (`mode="summarize"`) and general operational commands (`mode="generic"`), with guardrails, SoD approvals, and receipt checks. |
| **Analytical Constructs** | **Governed Metric (`MetricDefinition`)** | Pre-verified read-only SQL aggregation (e.g., `net_gmv_cny`) with lineage edges to dependent objects. |
| | **Federated Execution Recipe (`ExecutionRecipe`)** | Multi-step deterministic plan (up to 24 steps, 10,000 rows per object step) combining PostgreSQL, DuckDB/Parquet, REST, and MCP sources. |
| **Knowledge Assets** | **Playbook (`KnowledgeDoc`, `kind="playbook"`)** | Whole-document scenario runbook/SOP preserved intact for step-by-step Agent and human guidance. |
| | **Concept Wiki (`KnowledgeDoc`, `kind="wiki"`)** | Deep Markdown documentation bound to any `object`, `relation`, `operator`, `metric`, or `action`. |

To scale cleanly to hundreds of objects, **Semantic Views (`OntologyView`)** group related objects, relations, operators, metrics, and actions into focused domain slices (e.g., `sre-rca`, `finance-close`).

---

## 3. Lifecycle Pipeline

```mermaid
flowchart TD
  A["1. Connect & Scan Sources\n(RDBMS / DuckDB / REST / MCP / Code / Docs)"] --> B["2. Mine Proposals\n(Built-in Heuristics + BYO Agent Runtime)"]
  B --> C["3. Resolve P0 Conflicts & Review\n(Decision Dossier + SoD + Semantic Review)"]
  C --> D["4. Savepoint Preview & Digest Lock\n(Live Metrics + Eval Scenarios + SHA-256)"]
  D --> E["5. Atomic Publish & Revision Snapshot\n(8-table Versioned Commit + One-Click Rollback)"]
  E --> F["6. Serve & Observe\n(Decision Desk / CLI / MCP / Drift Polling / Trace Eval)"]
  F -->|Source Drift or New Docs| B
  F -->|Successful Traces| G["Distill Playbooks"]
```

### Mining & Conflict Detection
- Scans physical schemas, row/enum statistics, ORM models, SQL queries, and Markdown specifications.
- Detects 3-way discrepancies (e.g., an enum value observed in the database that disagrees with code or PRD) and packages each finding into a `DecisionDossier` with evidence anchors.
- Automatically generates or reverse-upgrades Concept Wikis while respecting `human_pinned` locks.

### Savepoint Preview & Atomic Release
- Preview applies a draft `Changeset` inside a PostgreSQL `SAVEPOINT`, executes live governed metrics and `EvalScenario` checks, computes a SHA-256 preview digest, and rolls back cleanly.
- Publishing acquires row locks on the namespace, ontology, and changeset, enforces zero unresolved P0 conflicts, verifies `base_version`, `source_digest`, and `preview_digest`, commits atomically, and writes a full `OntologyRevision` snapshot for instant rollback.
- Supports `SAFE_METADATA_KEYS` fast-path for pure copy/description edits, `aliases` for non-breaking renames, and `retire_at` scheduled retirement with `RESOURCE_RETIRED` error-budget isolation.

---

## 4. Runtime Query & Resilience Architecture

### Multi-Tier Retrieval & Execution
1. **Tier 1 — Governed Fast-Path (`resolve`)**: Matches published Governed Metrics and Federated Execution Recipes for deterministic, audited answers.
2. **Tier 2 — Structured Object, Relation & Operator Queries**:
   - `query instance`: 11 filter operators (`eq`, `ne`, `in`, `contains`, `starts_with`, `like`, `gt`, `gte`, `lt`, `lte`, `is_null`) with safe SQL `ESCAPE '\'` escaping, remote parameter pushdown, cursor/offset pagination, and rollups.
   - `query relation`: Bidirectional runtime graph traversal with target-side filtering.
   - `query operator`: Validates `required_inputs` / `required_input_groups` (`any_of`, `exactly_one_of`, `at_most_one_of`) before invoking remote HTTP/POST, MCP, or SQL backends.
3. **Tier 3 — Cross-Source Federated DuckDB + SQLGlot Firewall**: Rejects DDL/DML and `SELECT *`, enforces row-level scope predicates for consumer grants, and masks PII columns when required.

### Connector Resilience & Observability
- **Structured Error Classification (`ConnectorErrorCode`)**: Normalizes HTTP errors and HTTP 200 JSON business errors into machine-readable codes (`UPSTREAM_TIMEOUT`, `RATE_LIMITED`, `AUTH_EXPIRED`, `MISSING_REQUIRED_INPUT`, `CIRCUIT_OPEN`, etc.) with bilingual (`zh`/`en`) `error` and `suggestion` guidance.
- **Circuit Breaker & Concurrency Bulkhead**: Trips per source after consecutive upstream failures and bounds per-source concurrent calls.
- **Connection & Token Reuse**: OAuth2 token TTL caching and pooled MCP HTTP sessions.
- **Capability Probe**: Verifies multi-field filters, operators, and relations against live sources using `$now` sample templates and stores health results in `query_contract_json`.
- **Worker Drift & Backoff**: Periodic drift polling marks affected recipes `stale`, generates deduplicated `DRIFT_REINDUCE` drafts, and applies exponential backoff for persistently failing sources.

---

## 5. Internationalization (i18n)

- **Frontend (`frontend/src/i18n.tsx`)**: React context (`useI18n()`) with `zh` / `en` switching persisted in `localStorage`, synchronizing `<html lang>`, document title, number/time formatting, and sending `Accept-Language` on every API call.
- **Backend (`backend/src/ontopulse/core/i18n.py`)**: Per-request `ContextVar` populated from `Accept-Language` by middleware, localizing structured connector errors and suggestions. Workspace `Namespace.language` controls the default language for auto-synthesized Concept Wikis.
- **CLI (`--lang zh|en` / `ONTOPULSE_LANG`)**: Sends `Accept-Language` on every command and persists preferred language in CLI profiles.
