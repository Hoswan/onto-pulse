# Playbooks & Concept Wikis

<p><strong>English</strong> | <a href="zh-CN/playbooks-and-wikis.md">简体中文</a></p>

Structured database tables and APIs only tell half the story. Enterprise teams also rely on **operational runbooks (Playbooks)** and **deep domain explanations (Concept Wikis)** to interpret edge cases, diagnose incidents, and make consistent decisions.

onto-pulse treats both as structured, versioned knowledge assets in `knowledge_docs` and `knowledge_doc_bindings` — **never shattering them into lossy RAG chunks**.

---

## 1. Two Distinct Knowledge Patterns

| Aspect | Playbook (`kind="playbook"`) | Concept Wiki (`kind="wiki"`) |
| --- | --- | --- |
| **Purpose** | Whole-document operational guide / troubleshooting SOP for a specific scenario | Deep conceptual reference explaining a single domain primitive |
| **Integrity** | Always retrieved and displayed as one complete document | Always attached to a specific primitive (`primary_wiki` or `reference_wiki`) |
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

## 5. Test a Concept Wiki with a new reader

During mining, `onto-mine` explains the purpose, participants and meaning of one instance before discussing related concepts, rules and exceptions. Distinguish three kinds of evidence.

| Content | Writing guidance |
| --- | --- |
| General background | Use everyday language. Mark hypothetical illustrations. Common practice alone cannot establish company policy. |
| Enterprise facts | Cite a section, definition or code location. A foreign key alone cannot establish approval authority. |
| Sample findings | Keep the query method, time, scope and unit. Explain selection limits and unsupported conclusions. |

Ask an evaluator using `onto-eval` to coordinate an independent comprehension test with a fresh reader session. This exercise is separate from the automated checks in `eval semantic-review`.

1. Freeze the version, questions and scoring key. Test plain-language explanation, distinctions, new calculations, changed conditions, missing evidence and unfamiliar terms. Keep the answer key with the evaluator.
2. Give a fresh reader with no mining context only the **Blind reader instructions** section, CLI access, the target and the questions. Collect answers, citations and missing evidence using only the primary article.
3. Save those answers before allowing a second pass through explicitly referenced Wikis. Log the targets, corrections and gaps. Neither pass uses source files, Playbooks or live business queries.
4. Score each pass separately. Give 2 points for complete supported reasoning, 1 for a partial answer and 0 for an incorrect, unsupported assertion or irrelevant answer. Identifying missing evidence can earn full credit for an underdetermined question. Flag invented permissions or unauthorized actions as critical failures. Distinguish article gaps from reader errors. Preserve the original answers and retest revisions with a fresh reader and new questions.

The only reader command is `ontopulse schema wiki <Target> --json`. Read the article in `primary_wiki.content_markdown`, check its version with `primary_wiki.content_hash` and report missing pages or changes.

## 6. Make the article stand on its own

A reader new to the domain should be able to explain related concepts, work through a fresh example and tell what changes when a condition changes. Define each term in context. For example, explain whether closing a ticket affects an outstanding balance, what the invoice records and which receipts and credits affect the balance. Check these distinctions against company evidence.

```bash
ontopulse mine wiki-plan --file baseline.json --target Order --json
ontopulse mine wiki-plan --file proposal.json --check --json
ontopulse schema wiki Order
ontopulse schema wiki Order --focus "How does closing a ticket affect the invoice balance?" --json
ontopulse schema wiki Order --evidence --json
```

- Research the roles, neighboring concepts and rules in priority order. Follow indirect conditions that change a decision. The offline check exits nonzero for missing articles, duplicate primary articles, missing sources and unmatched neighbor names. Review synonyms and definitions manually. A mention alone proves little. Run the plan on a proposal with `--target` to check aliases and original rule wording. Pair official terms with their explanations and distinguish the reviewer, the evidence and approval authority.
- Explain applicable rules inline and cite original evidence, `rule:<name>` and `wiki:<target>` in `source_anchors`. When publishing a change to an existing rule, articles citing that rule in the same ontology are flagged for review unless rewritten in the same change. Earlier articles need these references for drift tracking.
- Default output shows the primary Markdown. Use `--json` for the full response. Focused keyword lookup returns up to three primary paragraphs, one paragraph per directly cited article from the same ontology (up to two articles) and three related rules. The paragraph budget is 2,400 characters. A stale primary article or no match causes a nonzero exit. Excerpts can omit context and cannot authorize actions. Add `--evidence` for anchors, hashes and rule expressions. Unresolved rules appear separately.

### Reproduce reading costs

Freeze the target, ordered questions and key in `rubric.json`. Save each raw CLI JSON response under the review directory in reading order. Each must contain one current published article, starting with the rubric target. Subsequent articles must be referenced by the primary article. Report focused retrieval separately.

In this one-question `review.json`, the evaluator marks the first sufficient response with `sufficient_at`. Omit it when unknown. Map extra reads to one-based question numbers. Missing mappings leave per-question cost unknown. Each read can include a `sha256` to verify the exact response. Use the same `gap` for a common omission across questions.

```json
{
  "rubric_sha256": "replace with SHA-256 of the frozen rubric",
  "independent": true,
  "violations": [],
  "undefined_terms": [],
  "critical_failure": false,
  "grades": [
    {"category":"cross-domain","first":1,"linked":2,"reason":"Needed the credit rule","gap":"credit","sufficient_at":2}
  ],
  "reads": [{"file":"order.json"},{"file":"invoice.json","questions":[1]}]
}
```

```bash
ontopulse eval wiki-review --rubric rubric.json --file new/review.json --previous old/review.json --json
```

The CLI checks versions, aggregates reviewer scores and measures reading volume. Body characters include Markdown. Response characters include metadata and formatting. Install the optional `tiktoken` package and add `--tokenizer o200k_base` to count response tokens under the same encoding for both runs. First use may download the encoding. The totals exclude model reasoning and answers.
