# CLI & MCP Command Reference

<p><strong>English</strong> | <a href="zh-CN/cli-and-mcp.md">简体中文</a></p>

onto-pulse exposes a **symmetrical, progressive-disclosure interface** across the `ontopulse` CLI and the Workspace HTTP / Stdio MCP servers. Agents learn one mental model and can switch seamlessly between CLI and MCP.

---

## 1. Global CLI Flags & Environment Variables

```bash
ontopulse [--profile <name>] [--server-url <url>] [--workspace <slug>] \
          [--lang zh|en] [--compact] [--fields f1,f2] <command> ...
```

| Flag | Environment Variable | Purpose |
| --- | --- | --- |
| `--profile <name>` | — | Select a saved profile in `~/.ontopulse/profiles/<name>/config.json` |
| `--server-url <url>` | `ONTOPULSE_SERVER_URL` | Control-plane API base URL (default: `http://localhost:8000`) |
| `--workspace <slug>` | `ONTOPULSE_WORKSPACE` | Target workspace / namespace slug |
| `--lang zh\|en` | `ONTOPULSE_LANG` | Sets `Accept-Language` header for bilingual API & error messages |
| `--compact` | — | Emit compact single-line JSON (recommended for Agent token efficiency) |
| `--fields a,b` | — | Project only selected top-level JSON fields in output |
| *(via stdin / env)* | `ONTOPULSE_GRANT_KEY` | Consumer, builder, approver, or runtime credential key |

> Inside a daemon-dispatched Agent task, `ONTOPULSE_TASK_TOKEN` and `ONTOPULSE_TASK_ID` take strict precedence over human profiles.

---

## 2. Complete Command & MCP Symmetry Table

### Schema & Discovery

| CLI Command | MCP Tool | Description |
| --- | --- | --- |
| `ontopulse schema views` | `onto_schema_views` | List domain Semantic Views to narrow large ontologies |
| `ontopulse schema discover [--view <slug>]` | `onto_schema_discover` | List published objects, relations, operators, metrics, actions, and playbook counts |
| `ontopulse schema show <Object>` | `onto_schema_show` | Inspect full schema, properties, relations, attached operators, and wiki availability for an object |
| `ontopulse schema operator <Object.op>` | `onto_schema_operator` | Inspect required inputs, input groups (`any_of` / `exactly_one_of`), and probe health for a read-only operator |
| `ontopulse schema wiki <name> [--kind object\|relation\|operator\|metric\|action]` | `onto_schema_wiki` | Read the full human- & Agent-readable Concept Wiki Markdown bound to a primitive |
| `ontopulse mine wiki-plan --file proposal.json --check` | CLI | Inspect primary articles, vocabulary, sources and rule references offline. See the [author and reviewer guide](playbooks-and-wikis.md). |
| `ontopulse eval wiki-review --rubric rubric.json --file review.json` | CLI | Audit reviewer scores and CLI reading costs offline |

### Live Query & Traversal

| CLI Command | MCP Tool | Description |
| --- | --- | --- |
| `ontopulse resolve "<question>"` | `onto_resolve` | Fast-path resolution against published Governed Metrics and Federated Recipes (returns `context_pack` on miss) |
| `ontopulse query object <Object> [--field:op val ...] [--fields ...] [--limit N] [--cursor C] [--rollup JSON]` | `onto_query_object` | Query live object instances with 11 filter operators, pagination, and rollups |
| `ontopulse query relation <Object> <Relation> --id <val> [--direction outgoing\|incoming] [--target-filter k=v]` | `onto_query_relation` | Traverse runtime graph edges across FK, bridge tables, or adjacency APIs |
| `ontopulse query operator <Object.op> [--param val ...] [--describe]` | `onto_query_operator` | Execute a parameterized read-only query operator (logs, traces, metrics, code search) |
| `ontopulse query ask "<question>" [--trace]` | `onto_query_ask` | Run full multi-tier natural-language retrieval with execution trace |

### Playbooks (Whole-Document Operational Guides)

| CLI Command | MCP Tool | Description |
| --- | --- | --- |
| `ontopulse playbook list [--domain <tag>] [--origin manual\|extracted\|distilled]` | `onto_playbook_search` | Browse all published Playbooks |
| `ontopulse playbook search "<query>" [--limit 5]` | `onto_playbook_search` | Search Playbooks by title, summary, trigger patterns, or bound primitives |
| `ontopulse playbook show <slug>` | `onto_playbook_show` | Retrieve the **complete, unchunked** Playbook Markdown and bound primitives |
| `ontopulse playbook distill --title "<title>" --trace-ids id1,id2 [--domain <tag>]` | — | Distill successful Agent execution traces into a reusable Playbook |

### Controlled Write Actions & Approvals

| CLI Command | MCP Tool | Description |
| --- | --- | --- |
| `ontopulse action list` | `onto_action_list` | List published write actions and parameter schemas |
| `ontopulse action exec <name> --dry-run\|--submit [--resume] [--param val ...]` | `onto_action_request` | Preview guardrails (`--dry-run`) or submit an approval request (`--submit`) |
| `ontopulse action mine` | `onto_action_request` | Check status, approval state, and receipts for your submitted action requests |
| `ontopulse action approve <request_id> [--comment "..."]` | — | Approve a pending request using an independent reviewer credential (SoD enforced) |
| `ontopulse action execute <request_id>` | — | Execute an approved request with `ActionClaim` idempotency protection |
| `ontopulse action reconcile <request_id>` | — | Reconcile uncertain destination receipts |

### Setup, Unified L1+L2 Mining, Evaluation & Runtime Daemon

| CLI Command | Description |
| --- | --- |
| `ontopulse setup [--url <url>] [--workspace <slug>] [--skills-target auto\|all\|...]` | Guided one-stop onboarding: saves profile, verifies connectivity, syncs `onto-consume` / `onto-mine` (L1+L2) / `onto-eval` Skills, prints MCP config, and optionally starts the daemon |
| `ontopulse mine baseline --out baseline.json` | Stage 1 (L1) deterministic structural baseline extraction for `onto-mine` L2 enrichment |
| `ontopulse mine drift` | Inspect upstream schema, codebase, and document drift in the workspace |
| `ontopulse mine dispatch [--runtime-id <id>] [--goal "..."]` | Queue a unified L1+L2 `onto-mine` task for an online local Agent Runtime |
| `ontopulse proposal submit --file proposal.json [--dry-run]` | Validate (`--dry-run`) and submit a unified proposal into Review Workbench |
| `ontopulse source probe <source_id>` | Run live Capability Probe across fields, operators, relations, and QueryOperators |
| `ontopulse eval run [--changeset-id <id>] [--failed-only]` | Run regression evaluation suite and print pass rate & failures |
| `ontopulse eval semantic-review` | Run 6-rule ontology & view semantic quality review |
| `ontopulse eval grade-trace --file rubric.json [--llm-judge]` | Grade a multi-turn Agent investigation trace with deterministic rubric + optional LLM judge |
| `ontopulse skill install --target all\|claude\|codex\|antigravity\|cursor\|opencode` | Manually install portable `SKILL.md` bundles into local coding agents |
| `ontopulse daemon start \| status \| runtimes` | Detect local coding agent CLIs, register runtimes, and claim queued L1+L2 mining/eval tasks |

---

## 3. Query Filter Operators (`query object`)

All 11 filter operators use `--<field>:<op> <value>` (omitting `:<op>` defaults to `:eq`):

| Operator | Syntax Example | Meaning |
| --- | --- | --- |
| `eq` | `--status DELIVERED` or `--id:eq AL-01` | Exact equality |
| `ne` | `--status:ne CANCELLED` | Not equal |
| `in` | `--region:in East,North` | Comma-separated membership list |
| `contains` | `--message:contains timeout` | Substring match (escaped SQL `LIKE ... ESCAPE '\'` or remote pushdown) |
| `starts_with` | `--order_no:starts_with ORD-2026` | Prefix match |
| `like` | `--name:like %ledger%` | SQL wildcard pattern |
| `gt` / `gte` | `--latency_ms:gt 5000` / `--timestamp:gte 2026-12-21T10:00:00Z` | Greater than / greater than or equal |
| `lt` / `lte` | `--amount:lt 1000` / `--timestamp:lte 2026-12-21T10:02:00Z` | Less than / less than or equal |
| `is_null` | `--deleted_at:is_null true` | Null check (`true` / `false`) |

### Strict Field Validation & Pagination
- Unknown field names immediately return `INVALID_FILTER_OPERATOR` along with the list of valid fields for that object.
- Maximum page size is 200 rows. Always check `has_more` and `incomplete`, and paginate using `--cursor <next_cursor>` (or `--offset <next_offset>`).

---

## 4. Recommended Agent Investigation Flow

```bash
# 1. Check if a governed metric/recipe already answers the question
ontopulse resolve "What is active P1 alert count?" --compact

# 2. If open-ended investigation, find a Playbook and narrow by View
ontopulse playbook search "slow query timeout alert" --compact
ontopulse playbook show slow-query-timeout-rca
ontopulse schema views --compact
ontopulse schema discover --view sre-rca --compact

# 3. Inspect schema or Concept Wiki on demand
ontopulse schema show AlertEvent --compact
ontopulse schema wiki AlertEvent --kind object
ontopulse schema wiki AlertEvent --focus "Who reviews alerts?" --json
ontopulse schema wiki AlertEvent --evidence --json

# 4. Query instances, traverse relations, and invoke read-only operators
ontopulse query object AlertEvent --id:eq AL-20261221-01 --compact
ontopulse query relation AlertEvent ALERT_BELONGS_TO_APP --id AL-20261221-01 --compact
ontopulse query operator ServiceApp.search_logs \
  --app_name order-settlement-svc \
  --timestamp:gte 2026-12-21T10:00:00Z \
  --timestamp:lte 2026-12-21T10:02:00Z \
  --message:contains timeout --compact
```
