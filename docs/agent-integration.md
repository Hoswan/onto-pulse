# Agent & Runtime Integration Guide

<p><strong>English</strong> | <a href="zh-CN/agent-integration.md">简体中文</a></p>

onto-pulse supports two complementary Agent integration patterns:

| Goal | Integration Channel | Credential Type |
| --- | --- | --- |
| Query published data, read Playbooks/Wikis, trace lineage, submit feedback | `ontopulse` CLI or Workspace HTTP / Stdio MCP | Consumer Grant (supports table/column/row scoping) |
| Preview, submit, or track controlled write actions | CLI or action-enabled MCP | Action-authorized Submitter Grant (approvers use separate credentials) |
| Run ontology mining, semantic review, or evaluation diagnostics | Local BYO Agent Runtime Daemon (`ontopulse daemon`) | Runtime Daemon Key (exchanged for short-lived task tokens per job) |

---

## 1. Install CLI & Auto-Sync Agent Skills

Install the CLI with Python 3.12 and `uv`:

```bash
cd backend
uv sync --frozen --python 3.12
source .venv/bin/activate
ontopulse --help
```

Configure a profile (omit `--key-stdin` only in anonymous local dev environments):

```bash
ontopulse --profile demo setup \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --lang en \
  --key-stdin
```

Credentials are stored in `~/.ontopulse/profiles/demo/config.json` with `0600` permissions.

### Unified Guided Setup & Automatic Local Agent Skill Sync
Running `ontopulse setup` walks you through server URL, workspace selection, optional grant key, language, live health check, MCP config generation, and **automatically installs and updates** three versioned Agent Skills into local runtime skill directories (Claude Code, Codex, Antigravity, Cursor, OpenCode):

- **`onto-consume`**: Progressive-disclosure consumption guide (`resolve` → `playbook` → `schema views/discover/show/wiki` → `query object/relation/operator` → `exec`).
- **`onto-mine` (Unified L1 + L2 Pipeline)**: Always runs Stage 1 deterministic structural extraction (`ontopulse mine baseline --out baseline.json`) first to capture 100% of tables, columns, PKs, PII, ORM/FK/business-key relations, and P0 enum drift conflicts, then performs Stage 2 deep codebase/doc/sample mining for state machines, validation rules, governed metrics, read-only QueryOperators, Concept Wikis, and whole-document Playbooks, submitting ONE unified proposal (`mining_mode: "agent_l1_l2"`).
- **`onto-eval`**: Evaluation diagnostics, failure attribution (`cli_design` / `data_surface` / `agent_usage`), and minimal fix proposal workflow.

Re-run setup or manually install skills at any time:

```bash
ontopulse setup                                   # Interactive guided setup
ontopulse skill install --target all --mode all   # Install into all supported local agent dirs
ontopulse daemon status                           # Inspect detected local agent CLIs
```

---

## 2. Connecting via MCP

### Workspace HTTP MCP (Recommended for Shared / Remote Agents)

Each workspace exposes a Streamable HTTP MCP endpoint:

```text
http://localhost:8000/api/v1/namespaces/<workspace>/mcp
```

Pass the workspace grant key in `Authorization: Bearer <grant_key>` (and optional `Accept-Language: en` or `zh`). Example client configuration:

```json
{
  "mcpServers": {
    "onto-pulse": {
      "url": "http://localhost:8000/api/v1/namespaces/adventure-works/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_CONSUMER_GRANT_KEY",
        "Accept-Language": "en"
      }
    }
  }
}
```

### Local Stdio MCP

For local desktop MCP clients running directly against the control plane:

```json
{
  "mcpServers": {
    "onto-pulse-stdio": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/onto-pulse/backend", "ontopulse-mcp"],
      "env": {
        "ONTOPULSE_WORKSPACE": "adventure-works",
        "ONTOPULSE_GRANT_KEY": "YOUR_CONSUMER_GRANT_KEY",
        "ONTOPULSE_LANG": "en"
      }
    }
  }
}
```

> Write action tools on MCP are disabled by default on general consumer grants and must be explicitly enabled per grant in **Platform Settings → Access & Grants**.

---

## 3. Bring Your Own Agent Runtime (Codex / Claude Code / Custom)

Instead of locking you into an opaque built-in Agent, onto-pulse lets you attach your existing local AI coding runtime as a **mining and evaluation worker**:

1. In Studio, open **Platform Settings → Agent Runtimes** and issue a **Runtime Key**.
2. Start the local daemon on your machine or dedicated runner account:

```bash
# Using OpenAI Codex CLI
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime codex \
  --key-stdin

# Using Claude Code CLI
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime claude \
  --key-stdin

# Using a custom wrapper command
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime custom \
  --command "python my_agent_runner.py" \
  --key-stdin
```

### Security Isolation for Daemon Tasks
- The daemon claims queued `mining` or `evaluation` tasks via PostgreSQL `FOR UPDATE SKIP LOCKED` leases.
- Each claimed task receives an isolated, short-lived `ONTOPULSE_TASK_TOKEN` and `ONTOPULSE_TASK_ID`; human profile credentials in `~/.ontopulse` are never exposed to the spawned runtime.
- Submitted proposals always land in `DRAFT` changesets and must pass conflict review and Savepoint preview before publication.

---

## 4. Quick Verification Commands

```bash
# Governed metric fast-path
ontopulse --profile demo resolve "待核查客户数是多少？" --compact

# Progressive schema & wiki inspection
ontopulse --profile demo schema views --compact
ontopulse --profile demo schema discover --compact
ontopulse --profile demo schema show QualityCase --compact
ontopulse --profile demo schema wiki QualityCase --kind object

# Instance query & pagination
ontopulse --profile demo query object QualityCase \
  --fields id,case_code,purchase_line_id --limit 20 --compact
```
