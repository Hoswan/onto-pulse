# Documentation

<p><strong>English</strong> | <a href="zh-CN/README.md">简体中文</a></p>

Welcome to the **onto-pulse** documentation center. All core guides are maintained in both English and Simplified Chinese.

## Core Guides

| Guide | Description | Chinese |
| --- | --- | --- |
| [Architecture & Domain Model](architecture.md) | Objects, Executable Relations, Read-Only Query Operators, Controlled Write Actions, Metrics, Recipes, Playbooks, Concept Wikis, and execution tiers | [系统架构与领域模型](zh-CN/architecture.md) |
| [CLI & MCP Command Reference](cli-and-mcp.md) | Complete progressive-disclosure grammar for `ontopulse` CLI and Workspace HTTP / Stdio MCP tools | [CLI 与 MCP 命令参考](zh-CN/cli-and-mcp.md) |
| [Playbooks & Concept Wikis](playbooks-and-wikis.md) | Whole-document operational playbooks, 5-primitive Concept Wikis, reverse-association mining upgrades, and trace distillation | [Playbooks 与概念 Wiki 指南](zh-CN/playbooks-and-wikis.md) |
| [Agent & Runtime Integration](agent-integration.md) | Connecting Codex, Claude Code, Antigravity, Gemini CLI, custom daemons, and auto-synced Skills | [Agent 与运行端接入指南](zh-CN/agent-integration.md) |
| [Production Deployment & Operations](deployment.md) | Docker Compose, production security, environment variables, migrations, backups, and upgrades | [生产部署与运维指南](zh-CN/deployment.md) |

## Deep-Dive Technical References

- [Decision Workflows & Governance](decision-workflows.md) — End-to-end decision desk workflows, access grants, row-level scoping, and release verification.
- [Controlled Write Actions, Approvals & Reconciliation](decision-actions.md) — Risk tiers, 3-point recomputation, `ActionClaim` idempotency, auto-resume, and destination receipt reconciliation.
- [Validation Reports](validation-2026-12-16.md) — Multi-round independent Agent validation logs ([Dec 12](validation-2026-12-12.md), [Dec 14](validation-2026-12-14.md), [Dec 16](validation-2026-12-16.md)).

## Examples

- [Order Management Demo](../examples/oms_demo)
- [Cold-Chain Recall & Payout](../examples/cold_chain/README.md)
- [Alert Root-Cause Investigation](../examples/alert_rca)
- [SaaS Billing Governance](../examples/sim_saas_billing)

## Project Governance

- [Changelog](../CHANGELOG.md)
- [Contributing Guide](../CONTRIBUTING.md)
- [Security Policy](../SECURITY.md)
- [Code of Conduct](../CODE_OF_CONDUCT.md)
