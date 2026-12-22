# Security reporting

For suspected vulnerabilities use GitHub private vulnerability reporting if enabled. Otherwise ask a repository maintainer for a private contact method without disclosing sensitive details in a public issue. Provide the affected commit, scope and a minimal reproduction using synthetic data.

## Deployment boundaries

Use a private network, TLS termination and dedicated read-only credentials for each business source. Set `ONTOPULSE_ENV=production`, an independent high-entropy `ONTOPULSE_SECRET_KEY` and `ONTOPULSE_ADMIN_TOKEN`. Keep the key used to encrypt source configurations with protected backup material. Changing it alone makes existing connections unreadable.

Studio and the HTTP API use the same workspace grants. Only consumer grants support row filters. Without a row filter the caller can see all rows permitted by the other grant rules. A configured row policy denies unlisted tables and remote objects. This filtering takes place in the application. Use separate source credentials and database policies for stronger isolation. Builders, stewards, the shared administrator and task identities have broader data access. Protect source configuration privileges as trusted administration. Use individual grants or OIDC subjects for attributable approvals. Enforce HTTPS and keep the UI and API on the same origin. Audit records reside in the control database and need an external retention and integrity policy. See [deployment details](docs/decision-workflows.md). A task can inspect the workspace's source metadata and query published objects. Run daemons in dedicated operating-system accounts and directories with restricted network egress. Treat model providers as recipients of prompt and tool data. Restrict access to the credentials and database used by stdio servers.

Back up the control database, encryption keys and any uploaded files before upgrades. Restoring a definition version cannot undo writes to a business system or recreate historical source rows.

For external writes, register a separate, least-privilege destination. Explicitly restrict submitter and reviewer grants, protect each named credential and require the destination to check object eligibility and idempotency. Retain the action claims during backup and restore. A timeout requires reconciliation with the destination before any recovery. The [action guide](docs/decision-actions.md) describes persisted evidence, limitations and migration of outstanding requests.

Action submission, automatic execution after approval and MCP access are separate permissions. The CLI and HTTP API use a pure preview now. Upgrade API, CLI, MCP clients, Studio and workers together. Keep MCP writes disabled on general-purpose grants. Require separate people and credentials for approval levels. An approval credential alone does not prove a human is present. Configure low-risk limits only where individual requests can safely be authorized independently. These limits do not enforce a cumulative budget. A manually entered receipt is an authorized attestation, so operators must verify it against the destination ledger before confirming. An automated lookup must return the original request ID and full matching payload.

---

## 安全报告与生产边界（中文摘要）

- **漏洞报告**：如发现疑似安全漏洞，请优先通过 GitHub Private Vulnerability Reporting 私密提交，切勿在公开 Issue 中披露敏感细节，并附上受影响的提交号与脱敏最小复现步骤。
- **生产部署边界**：必须使用私网隔离、HTTPS 终止与同源部署，设置 `ONTOPULSE_ENV=production` 及高熵 `ONTOPULSE_SECRET_KEY` / `ONTOPULSE_ADMIN_TOKEN`，并为只读数据源与写动作目标分别使用最小权限独立凭据。
- **密钥与灾备**：升级前务必同时备份控制库、`ONTOPULSE_SECRET_KEY` 与上传文件目录；恢复时请保留 `action_claims` 防重发声明表。更多详情请参阅[生产部署与运维指南](docs/zh-CN/deployment.md)与[受控业务动作指南](docs/decision-actions.md)。

