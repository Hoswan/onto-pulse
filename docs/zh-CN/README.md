# 文档中心

<p><a href="../README.md">English</a> | <strong>简体中文</strong></p>

欢迎来到 **onto-pulse** 文档中心。所有核心指南均同步维护英文与简体中文版本。

## 核心指南

| 文档 | 说明 | English |
| --- | --- | --- |
| [系统架构与领域模型](architecture.md) | 业务对象、可执行关系、只读查询算子、受控写动作、治理指标、联邦方案、Playbooks、概念 Wiki 与查询执行分层 | [Architecture & Domain Model](../architecture.md) |
| [CLI 与 MCP 命令参考](cli-and-mcp.md) | `ontopulse` CLI 与 Workspace HTTP / Stdio MCP 对称渐进式命令手册 | [CLI & MCP Command Reference](../cli-and-mcp.md) |
| [Playbooks 与概念 Wiki 指南](playbooks-and-wikis.md) | 整篇业务场景手册、五类原语概念 Wiki、挖掘自动合成与反向关联升级、执行轨迹提炼 | [Playbooks & Concept Wikis](../playbooks-and-wikis.md) |
| [Agent 与运行端接入指南](agent-integration.md) | 接入 Codex、Claude Code、Antigravity、Gemini CLI、自定义运行端与自动同步 Skills | [Agent & Runtime Integration](../agent-integration.md) |
| [生产部署与运维指南](deployment.md) | Docker Compose、生产安全加固、环境变量、数据库迁移、备份恢复与版本升级 | [Production Deployment & Operations](../deployment.md) |

## 专题与验收文档

- [决策工作流与治理详解](../decision-workflows.md) — 决策台使用、岗位授权、行级范围过滤与发布核验。
- [受控业务动作、审批与对账指南](../decision-actions.md) — 风险分级审批、三点复算、`ActionClaim` 防重发、自动续办与回执对账。
- [多轮独立 Agent 验收记录](../validation-2026-12-16.md) — 历次独立端到端实测与范围限制（[12月12日](../validation-2026-12-12.md)、[12月14日](../validation-2026-12-14.md)、[12月16日](../validation-2026-12-16.md)）。

## 示例项目

- [订单管理示例（`examples/oms_demo`）](../../examples/oms_demo)
- [冷链召回与赔付闭环（`examples/cold_chain`）](../../examples/cold_chain/README.md)
- [SRE 告警根因排查（`examples/alert_rca`）](../../examples/alert_rca)
- [SaaS 订阅计费治理（`examples/sim_saas_billing`）](../../examples/sim_saas_billing)

## 项目规范

- [变更日志（CHANGELOG）](../../CHANGELOG.md)
- [贡献指南（CONTRIBUTING）](../../CONTRIBUTING.md)
- [安全说明（SECURITY）](../../SECURITY.md)
- [行为准则（CODE OF CONDUCT）](../../CODE_OF_CONDUCT.md)
