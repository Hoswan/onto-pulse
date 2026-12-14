# Security reporting

For suspected vulnerabilities use GitHub private vulnerability reporting if enabled. Otherwise ask a repository maintainer for a private contact method without disclosing sensitive details in a public issue. Provide the affected commit, scope and a minimal reproduction using synthetic data.

## Deployment boundaries

Use a private network, TLS termination and dedicated read-only credentials for each business source. Set `ONTOPULSE_ENV=production`, an independent high-entropy `ONTOPULSE_SECRET_KEY` and `ONTOPULSE_ADMIN_TOKEN`. Keep the key used to encrypt source configurations with protected backup material. Changing it alone makes existing connections unreadable.

The Studio is an administrator console. API grants apply per workspace. SQL allowlists, column exclusions, document labels and object redaction do not provide row isolation. A task can inspect the workspace's source metadata and query published objects. Run daemons in dedicated operating-system accounts and directories with restricted network egress. Treat model providers as recipients of prompt and tool data. Restrict access to the credentials and database used by stdio servers.

Back up the control database, encryption keys and any uploaded files before upgrades. Restoring a definition version cannot undo writes to a business system or recreate historical source rows.
