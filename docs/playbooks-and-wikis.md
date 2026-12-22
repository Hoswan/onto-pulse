# Playbooks & Concept Wikis

<p><strong>English</strong> | <a href="zh-CN/playbooks-and-wikis.md">简体中文</a></p>

Structured database tables and APIs only tell half the story. Enterprise teams also rely on **operational runbooks (Playbooks)** and **deep domain explanations (Concept Wikis)** to interpret edge cases, diagnose incidents, and make consistent decisions.

onto-pulse treats both as structured, versioned knowledge assets in `knowledge_docs` and `knowledge_doc_bindings` — **never shattering them into lossy RAG chunks**.

---

## 1. Two Distinct Knowledge Patterns

| Aspect | Playbook (`kind="playbook"`) | Concept Wiki (`kind="wiki"`) |
| --- | --- | --- |
| **Purpose** | Whole-document operational guide / troubleshooting SOP for a specific scenario | Deep conceptual reference explaining a single domain primitive |
| **Integrity** | Always retrieved and displayed as one complete document | Always attached to a specific primitive (`primary_wiki` or `reference`) |
| **Bound Targets** | Links to all involved objects, relations, operators, metrics, and actions | Bound to any of the 5 primitives: `object`, `relation`, `operator`, `metric`, `action` |
| **Creation Paths** | 1. Extracted from runbook docs during mining<br>2. Authored/edited in Studio **Playbooks**<br>3. Auto-distilled from successful Agent execution traces | 1. Extracted from PRDs/specs during mining<br>2. Auto-synthesized from schema/samples/code when no doc exists<br>3. Edited & pinned inline in **Ontology Graph** |
| **Agent Consumption** | `ontopulse playbook search` → `playbook show <slug>` (`onto_playbook_search` / `onto_playbook_show`) | `ontopulse schema wiki <name> [--kind <kind>]` (`onto_schema_wiki`) |

---

## 2. How Concept Wikis Evolve Automatically

A common real-world problem is that teams rarely maintain one clean document per concept — either documentation does not exist yet, or a single specification describes ten concepts at once.

onto-pulse handles the full evolution lifecycle automatically during ontology mining:

1. **Bootstrap Without Docs (`origin="synthesized"`)**:
   If no business document covers an object, relation, operator, metric, or action, mining synthesizes a clean, readable Markdown Concept Wiki using physical schema metadata, observed enum samples, code symbols, and runnable CLI examples (in the workspace's configured language `zh` or `en`).
2. **Reverse-Association Upgrade (`synthesized` → `extracted`)**:
   When a user later uploads a PRD or runbook and triggers mining again, the mining engine matches relevant sections to existing primitives, automatically upgrades `synthesized` Wikis into authoritative `extracted` Wikis with source anchors, and preserves version history.
3. **Human Lock Protection (`human_pinned=true`)**:
   When a domain steward edits a Concept Wiki inline in **Ontology Graph** (or via API), it is pinned (`human_pinned=true`). Subsequent mining runs **never overwrite** pinned Wikis silently — instead, if newly ingested documents contradict a pinned Wiki, onto-pulse raises a reviewable conflict/staleness alert (`is_stale=true`) for human arbitration.

---

## 3. Whole-Document Playbooks & Trace Distillation

### Why Whole-Document Instead of RAG Chunks?
Splitting a multi-step incident runbook or financial reconciliation procedure into 500-token RAG chunks routinely loses preconditions, control windows, negative exclusions, or escalation guardrails. Every Playbook in onto-pulse is indexed by metadata (`title`, `summary`, `trigger_patterns`, `domain_tag`, and bound primitives) for fast search, and returned **verbatim in full** on `show`.

### Automatic Distillation from Successful Traces
When Agents or operators repeatedly solve a class of problem successfully, onto-pulse can distill those verified `AgentTrace` records into a structured Playbook:

- **Studio**: Open **Playbooks** → click **Distill from Traces** → enter a title, optional domain tag, and select successful trace IDs.
- **CLI**:
  ```bash
  ontopulse playbook distill \
    --title "Slow Query Timeout Alert RCA" \
    --domain sre-rca \
    --trace-ids trace-001,trace-002
  ```
- **API**: `POST /api/v1/namespaces/{slug}/knowledge/playbooks/distill`

---

## 4. Managing Knowledge in Studio & CLI

### Studio Workflows
- **Playbooks View** (left sidebar): Search, filter by domain or origin (`manual`, `extracted`, `distilled`), inspect bound primitives, author new Playbooks, edit Markdown, pin locks, or distill new Playbooks from traces.
- **Ontology Graph Inspector**: Click any published Object or Metric node to read its **Concept Wiki** directly in the right drawer, check provenance (`Extracted` / `Synthesized` / `Manual`) and staleness badges, or click **Edit / Add Wiki** to save and pin immediately.

### CLI Examples

```bash
# Search and read a whole Playbook
ontopulse playbook search "cold chain compensation" --compact
ontopulse playbook show cold-chain-recall-payout

# Read Concept Wikis for any of the 5 primitives
ontopulse schema wiki Order --kind object
ontopulse schema wiki ALERT_BELONGS_TO_APP --kind relation
ontopulse schema wiki ServiceApp.search_logs --kind operator
ontopulse schema wiki net_gmv_cny --kind metric
ontopulse schema wiki limit_app_traffic --kind action
```
