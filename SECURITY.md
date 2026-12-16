# Security reporting

For suspected vulnerabilities use GitHub private vulnerability reporting if enabled. Otherwise ask a repository maintainer for a private contact method without disclosing sensitive details in a public issue. Provide the affected commit, scope and a minimal reproduction using synthetic data.

## Deployment boundaries

Use a private network, TLS termination and dedicated read-only credentials for each business source. Set `ONTOPULSE_ENV=production`, an independent high-entropy `ONTOPULSE_SECRET_KEY` and `ONTOPULSE_ADMIN_TOKEN`. Keep the key used to encrypt source configurations with protected backup material. Changing it alone makes existing connections unreadable.

Studio and the HTTP API use the same workspace grants. Only consumer grants support row filters. Without a row filter the caller can see all rows permitted by the other grant rules. A configured row policy denies unlisted tables and remote objects. This filtering takes place in the application. Use separate source credentials and database policies for stronger isolation. Builders, stewards, the shared administrator and task identities have broader data access. Protect source configuration privileges as trusted administration. Use individual grants or OIDC subjects for attributable approvals. Enforce HTTPS and keep the UI and API on the same origin. Audit records reside in the control database and need an external retention and integrity policy. See [deployment details](docs/decision-workflows.md). A task can inspect the workspace's source metadata and query published objects. Run daemons in dedicated operating-system accounts and directories with restricted network egress. Treat model providers as recipients of prompt and tool data. Restrict access to the credentials and database used by stdio servers.

Back up the control database, encryption keys and any uploaded files before upgrades. Restoring a definition version cannot undo writes to a business system or recreate historical source rows.

For external writes, register a separate, least-privilege destination. Explicitly restrict submitter and reviewer grants, protect each named credential and require the destination to check object eligibility and idempotency. Retain the action claims during backup and restore. A timeout requires reconciliation with the destination before any recovery. The [action guide](docs/decision-actions.md) describes persisted evidence, limitations and migration of outstanding requests.
