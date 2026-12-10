# onto-pulse

**Local-First, Cloud-Agnostic Open-Source Enterprise Ontology Graph Platform for AI Agents.**

`onto-pulse` is an open-source, self-hostable alternative to AWS Context designed for B2B enterprise developers. Connect your relational databases, DuckDB/lakehouse files, documents, and codebases in place (zero data movement), run multi-agent ontology mining with full evidence dossiers, co-curate your business ontology through an interactive Q&A Co-pilot, and serve governed enterprise context to any AI agent over MCP.

## Core Highlights

- **Zero-Copy Multi-Source Connectivity**: PostgreSQL, MySQL, SQLite, DuckDB (Parquet/CSV/JSONL), Enterprise Documents (Markdown/PDF/DOCX), and **Codebase AST Mining** (Python, TypeScript/JS, Go, Java, SQL/dbt via Tree-sitter + SQLGlot).
- **4-Layer Governed Ontology Model**: Physical Assets -> Semantic Ontology -> Grounding & Cross-Source Conflicts -> Immutable `DecisionDossier` Provenance, with lossless **W3C OWL 2 (Turtle) + SHACL + R2RML** export & validation.
- **Evidence-Backed Human-Agent Co-Curation**: Background agents mine silently and persist full rationale, hard evidence anchors, rejected alternatives, and open ambiguities. Humans review and refine the ontology via an interactive Q&A Co-pilot equipped with live read-only data/code probes.
- **Performance & Stability First**: Single transactional backbone (**PostgreSQL 17 + pgvector**) paired with native C++/Rust engines (**DuckDB**, **Tree-sitter**, **pyoxigraph**, **SQLGlot**, **Pydantic v2**).

## Quick Start (Local)

```bash
# 1. Start PostgreSQL 17 + pgvector
make up-db

# 2. Install backend dependencies (requires uv)
make setup

# 3. Apply database migrations
make migrate

# 4. Run API server & background worker
make api
make worker
```

## License

Apache-2.0
