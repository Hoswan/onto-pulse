# AGENTS.md — Coding Agent Guide for `onto-pulse`

This repository is **onto-pulse**, an open-source enterprise ontology platform. Any Coding Agent (Antigravity, Claude Code, Codex, Cursor, OpenCode) working with or mining ontologies in this repo MUST follow the workflows below.

---

## 1. Ensure `ontopulse` CLI & Agent Skills Are Installed

Check if `ontopulse` is already on `PATH`:

```bash
command -v ontopulse || ./scripts/install-cli.sh
```

*(Alternatively, run `uv run --directory backend ontopulse ...` without global installation, or install from GitHub anywhere via `uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"`.)*

Then run the unified guided setup once to configure server URL, workspace, language, and **auto-sync** the bundled Agent Skills (`onto-consume`, `onto-mine`, `onto-eval`):

```bash
ontopulse setup                                                 # Interactive wizard
# Or non-interactive:
ontopulse setup --url http://localhost:8000 --workspace <slug> --non-interactive
```

Run `ontopulse --help` at any time for the complete command reference.

---

## 2. Mandatory Ontology Mining Workflow (`onto-mine`: L1 + L2 Unified Pipeline)

> **CRITICAL RULE**: Do **NOT** call `POST /api/v1/namespaces/{slug}/mining/run` as a substitute for full ontology mining. `/mining/run` executes **L1 deterministic structural pre-scan only** (0-LLM) and does **not** mine business state machines, validation discrepancies, governed KPIs, or parameterized read-only query operators.

Whenever asked to mine or update an ontology, ALWAYS execute the **unified L1 + L2 `onto-mine` pipeline**:

1. **Stage 1 (L1 — Deterministic Structural Baseline, NEVER skip)**:
   ```bash
   ontopulse schema discover --json
   ontopulse mine baseline --out baseline.json --json
   ```
   - Extracts 100% of physical tables, columns, primary keys, PII flags, ORM/FK/business-key/value-inclusion relations, DB-vs-code enum drift conflicts, and baseline Playbooks/Wikis in milliseconds without persisting a half-baked Changeset.
   - Preserve valid L1 classes, columns, PII tags, relations, and P0 conflicts.

2. **Stage 2 (L2 — Deep Semantic, Business-Logic & Operational Mining)**:
   Inspect `baseline.json` (especially `l2_guidance.codebase_sources` and `l2_guidance.document_sources`), source assets (`ontopulse source assets <id>`), live samples (`ontopulse source sample` / `ontopulse source probe`), and actual codebase/document files to enrich & add:
   - Crisp domain `display_name` & `description` (bilingual where appropriate);
   - State machines, lifecycle transitions, authorization/SoD constraints, and frontend-vs-backend validation mismatches (`entity_kind: "rule"` or `"conflict"` with `triage_bucket: "p0_conflict"`);
   - Governed KPI metrics (`entity_kind: "metric"`) with validated `sql_expression`;
   - Parameterized read-only Query Operators (`entity_kind: "operator"`) bound to objects (e.g. `ServiceApp.search_logs`, `Case.audit_timeline`) with `binding_kind`, `binding_spec_json`, `input_schema_json`, `query_contract_json`, and working `sample_params`;
   - Whole-document Scenario Playbooks (`entity_kind: "playbook"`, never chunked) and upgraded doc-grounded Concept Wikis (`entity_kind: "wiki"`, `origin: "extracted"`).

3. **Stage 3 — Submit ONE Unified Proposal**:
   Merge L1 baseline items + L2 enrichments/additions into a single `proposal.json` reusing the existing `ontology_slug` and setting `"mining_mode": "agent_l1_l2"`:
   ```bash
   ontopulse proposal submit --file proposal.json --dry-run --json
   ontopulse proposal submit --file proposal.json --json
   ```

To connect your local Coding Agent CLI to Studio's task queue so Studio can dispatch L1+L2 mining and evaluation tasks automatically:
```bash
ontopulse daemon start
```

---

## 3. Consumption (`onto-consume`) & Evaluation (`onto-eval`)

- **Consume published ontology**:
  - Fast-path first: `ontopulse resolve "<question>" --compact`
  - Progressive discovery: `ontopulse schema views` → `ontopulse schema discover [--view <slug>]` → `ontopulse schema show <Object>` → `ontopulse schema wiki <Target>`
  - Whole-doc Playbooks: `ontopulse playbook search "<scenario>"` → `ontopulse playbook show <slug>`
  - Read-only queries: `ontopulse query object | relation | operator | metric | ask`
  - Governed write actions: `ontopulse exec plan | run | status | reconcile | feedback`
- **Evaluate & verify**:
  - `ontopulse eval run --failed-only --json`
  - `ontopulse eval semantic-review --json`
  - `ontopulse eval grade-trace --file trace_rubric.json [--llm-judge] --json`
  - `ontopulse source probe <source_id> --json`

---

## 4. Repository Development Commands

- Backend lint / typecheck / tests:
  - `uv run --directory backend ruff check src tests`
  - `uv run --directory backend pyright src`
  - `uv run --directory backend alembic check`
  - `uv run --directory backend pytest -q` *(stop `ontopulse-worker` container first if running locally so background polling doesn't race E2E queue tests)*
- Frontend build: `npm --prefix frontend run build`
- Local Docker stack: `docker compose up -d --build --wait`
