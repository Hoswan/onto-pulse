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
  --workspace oms-demo \
  --lang en \
  --key-stdin
```

Credentials are stored in `~/.ontopulse/profiles/demo/config.json` with `0600` permissions.

### Automatic Local Agent Skill Sync
When you run `ontopulse setup`, onto-pulse **automatically installs and updates** three versioned Agent Skills into local runtime skill directories (Codex, Claude Code, Antigravity, Gemini CLI):

- **`onto-consume`**: Progressive-disclosure consumption guide (`resolve` → `playbook` → `schema views/discover/show/wiki` → `query instance/relation/operator` → `action`).
- **`onto-mine`**: Ontology mining methodology, conflict evidence rules, Concept Wiki synthesis, and proposal JSON contract.
- **`onto-eval`**: Evaluation diagnostics, failure attribution (`cli_design` / `data_surface` / `agent_usage`), and fix proposal workflow.

Manage skills manually at any time:

```bash
ontopulse skill status
ontopulse skill sync
ontopulse skill list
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
      "url": "http://localhost:8000/api/v1/namespaces/oms-demo/mcp",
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
        "ONTOPULSE_WORKSPACE": "oms-demo",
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
  --workspace oms-demo \
  --runtime codex \
  --key-stdin

# Using Claude Code CLI
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace oms-demo \
  --runtime claude \
  --key-stdin

# Using a custom wrapper command
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace oms-demo \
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
ontopulse --profile demo resolve "What is Net GMV?" --compact

# Progressive schema & wiki inspection
ontopulse --profile demo schema views --compact
ontopulse --profile demo schema discover --compact
ontopulse --profile demo schema show Order --compact
ontopulse --profile demo schema wiki Order --kind object

# Instance query & pagination
ontopulse --profile demo query instance Order \
  --fields id,total_amount_cents,is_deleted --limit 20 --compact
```
