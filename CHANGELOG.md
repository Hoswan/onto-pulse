# Changelog

All notable changes to **onto-pulse** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Full Bilingual Support (English & Simplified Chinese)**:
  - Studio UI language switcher (`中文 / EN`) persisted in browser storage with full translation across all views and components.
  - Backend `Accept-Language` request middleware (`ontopulse.core.i18n`) localizing structured connector errors and suggestions.
  - Workspace-aware Concept Wiki synthesis (`Namespace.language`: `zh` / `en`).
  - CLI `--lang zh|en` global flag, `ONTOPULSE_LANG` environment variable, and `Accept-Language` header propagation.
- **Complete Bilingual Open-Source Documentation Suite**:
  - English (`README.md`, `docs/*.md`) and Simplified Chinese (`README.zh-CN.md`, `docs/zh-CN/*.md`) architecture, CLI/MCP, Playbooks & Wikis, Agent integration, and production deployment guides.
  - `CHANGELOG.md`, `CODE_OF_CONDUCT.md`, refreshed `CONTRIBUTING.md`, `SECURITY.md`, and GitHub issue/PR templates.
- **Whole-Document Playbooks & 5-Primitive Concept Wikis (`33f00d9`)**:
  - Dedicated `knowledge_docs` & `knowledge_doc_bindings` tables storing whole-document Playbooks and Concept Wikis (bound to `object`, `relation`, `operator`, `metric`, and `action`).
  - Automatic Concept Wiki synthesis during mining when docs are absent, automatic reverse-association upgrade when business documents are later added, and `human_pinned` conflict detection.
  - Trace-to-Playbook distillation (`POST /knowledge/playbooks/distill` & `ontopulse playbook distill`) and Studio **Playbooks** view + inline Wiki reader/editor in **Ontology Graph**.
  - Symmetrical CLI (`playbook list|search|show|distill`, `schema wiki`) and MCP tools (`onto_playbook_search`, `onto_playbook_show`, `onto_schema_wiki`).
- **Unified Domain Primitives & Auto-Syncing Agent Skills (`8a31918`)**:
  - Simplified model to **Objects + Executable Relations + Read-Only Query Operators + Controlled Write Actions**.
  - Symmetrical 3-level CLI & MCP taxonomy (`schema`, `query instance|relation|operator|ask`, `playbook`, `action`, `eval`, `daemon`, `skill`).
  - Built-in versioned Agent Skills (`onto-consume`, `onto-mine`, `onto-eval`) automatically synced to Codex, Claude Code, Antigravity, and Gemini CLI during `ontopulse setup`.
- **Dual-Mode Runtime & Enterprise Governance Hardening (`2f1d4c8` – `2f0008c`)**:
  - Bidirectional runtime instance-level relation traversal (`foreign_key`, bridge class, and `api_resolver`) with target filtering.
  - 11 query filter operators (`eq`, `ne`, `in`, `contains`, `starts_with`, `like`, `gt`, `gte`, `lt`, `lte`, `is_null`) with SQL `ESCAPE '\'` safety and remote pushdown.
  - Declarative OpenAPI-free HTTP/POST connectors, OAuth2 token TTL caching, MCP HTTP session reuse, structured `ConnectorErrorCode` classification, circuit breakers, concurrency bulkheads, and worker exponential backoff for failing sources.
  - Semantic Views (`schema views`, `--view`), multi-field & relation Capability Probes, 6-rule Semantic Review, Changeset Separation of Duties (`created_by`), `SAFE_METADATA_KEYS` review fast-path, Resource Aliases, and scheduled `retire_at` lifecycle guardrails.
  - Multi-turn Agent Trace rubric grading (`root_cause`, `scope_coverage`, `evidence_grounding`, `blind_integrity`, `honest_incomplete`, `efficiency`) with negation detection and nested error-code capture.
  - Generic non-monetary operational actions (`mode="generic"`) alongside financial batch reconciliation actions.

### Fixed
- Resolved CLI `--id` flag collision between `query instance` and `query relation`, and rejected unknown filter fields with valid field hints.
- Fixed implicit foreign-key detection, primary-key inference, declarative REST naming, and Markdown heading leakage during mining.
- Fixed blank initial Ontology Graph selection when a workspace has multiple ontologies, normalized `M:N` relation cardinality, and preserved active tab when switching workspaces.

## [0.1.0] - 2026-12-16

### Added
- Initial open-source release of **onto-pulse**:
  - Decision Desk for business users, Ontology Graph, Mining & Review Workbench, Evaluation suite, and Controlled Write Actions with 3-point recomputation, `ActionClaim` idempotency, and receipt reconciliation.
  - Multi-source connectors (PostgreSQL, MySQL, SQLite, DuckDB/Parquet, REST/OData, MCP, Codebase, Documents) with SQLGlot AST firewall.
  - Savepoint preview & SHA-256 digest release gate, 8-table atomic revision snapshots and rollback, drift polling, and BYO Agent Runtime daemon.
  - Order Management (`oms_demo`) and Cold-Chain Recall (`cold_chain`) end-to-end examples.
