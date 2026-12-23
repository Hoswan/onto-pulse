# Production Deployment & Operations

<p><strong>English</strong> | <a href="zh-CN/deployment.md">简体中文</a></p>

This guide covers deploying, securing, backing up, and upgrading **onto-pulse** in team and production environments. Also review [SECURITY.md](../SECURITY.md) before connecting real business data.

---

## 1. Service Topology

A standard deployment consists of four core components:

| Service | Container / Process | Responsibility |
| --- | --- | --- |
| **PostgreSQL 17** | `postgres` (`pgvector` + `pg_trgm`) | Control database storing workspaces, schemas, groundings, revisions, Playbooks/Wikis, action claims, and audit logs |
| **API Server** | `api` (`uvicorn ontopulse.main:app`) | REST API, Workspace HTTP MCP, Decision Desk & Query Engine, Savepoint Preview & Publish |
| **Background Worker** | `worker` (`ontopulse-worker`) | Scheduled source drift polling, exponential failure backoff, `retire_at` lifecycle sweep, approved action auto-resume (`--resume`) |
| **Web Studio** | `web` (Nginx + static SPA) | Bilingual (`EN / 中文`) frontend proxying `/api/*` to the API server on the same origin |
| *(Optional)* **BYO Runtime Daemon** | `ontopulse daemon start` | External local/runner worker executing delegated mining & evaluation jobs via Codex/Claude/Custom runtimes |

---

## 2. Production Configuration Checklist

Copy `.env.example` to `.env` and harden every secret and network setting before exposing the service:

```bash
ONTOPULSE_ENV=production
ONTOPULSE_SECRET_KEY=<generate-high-entropy-64-byte-secret>
ONTOPULSE_ADMIN_TOKEN=<generate-high-entropy-admin-token>
ONTOPULSE_DATABASE_URL=postgresql+asyncpg://ontopulse:<strong-password>@postgres:5432/ontopulse
ONTOPULSE_DATABASE_URL_SYNC=postgresql+psycopg://ontopulse:<strong-password>@postgres:5432/ontopulse
```

### Mandatory Security Controls
1. **Encryption Key Continuity**: `ONTOPULSE_SECRET_KEY` derives the Fernet key protecting stored `DataSource` credentials and `decision_token` payloads. Store it in a KMS/vault and back it up alongside the database — rotating it without re-encrypting makes saved data sources unreadable.
2. **Disable Anonymous Admin**: Always set `ONTOPULSE_ENV=production` and a non-empty `ONTOPULSE_ADMIN_TOKEN`. Issue individual workspace grants (or OIDC subjects) for builders, stewards, consumers, and approvers.
3. **TLS & Same-Origin**: Terminate HTTPS in front of `web` and route `/api/*` through the same origin. Keep `api` and `postgres` on a private network.
4. **Least-Privilege Source Credentials**: Use dedicated read-only database accounts for query sources. Register separate least-privilege write destinations for controlled actions.
5. **Model Provider Boundaries**: If you configure an optional LLM or connect an external BYO Agent Runtime, remember that prompts, schema snippets, and sampled evidence may be sent to that model provider. Run daemons under dedicated OS accounts with restricted egress.

---

## 3. Running with Docker Compose

```bash
# Build and start all services
docker compose up -d --build --wait

# Verify container health
docker compose ps
curl -fsS http://127.0.0.1:8000/health
```

### Running Database Migrations

Migrations run automatically on API startup in Compose, or explicitly before rolling out new replicas:

```bash
docker compose exec -T api uv run --no-sync alembic upgrade head
docker compose exec -T api uv run --no-sync alembic check
```

---

## 4. Backup, Restore & Upgrades

### Pre-Upgrade Checklist
1. **Check Pending Actions**: Inspect open or uncertain (`pending_verification` / `approved`) action requests before upgrading. See [Controlled Actions Guide](decision-actions.md).
2. **Back Up Control DB & Secrets**:
   ```bash
   pg_dump "$ONTOPULSE_DATABASE_URL_SYNC" --format=custom --file="ontopulse-$(date +%F).dump"
   ```
   Back up `ONTOPULSE_SECRET_KEY` and any local uploaded document directories simultaneously.
3. **Upgrade Together**: Upgrade `api`, `worker`, `web`, CLI profiles, and MCP clients together to keep schema and action contracts aligned.
4. **Run Migrations & Smoke Tests**:
   ```bash
   docker compose up -d --build api worker web
   docker compose exec -T api uv run --no-sync alembic upgrade head
   curl -fsS http://127.0.0.1:8000/health
   ```

### Restoring Ontology Versions vs. Database Backups
- **Ontology Revision Rollback**: Restoring a previous `OntologyRevision` in Studio or via API atomically rolls back all 8 ontology definition tables while validating active physical groundings. It does **not** undo external writes already executed by Actions.
- **Control DB Restore**: Always retain `action_claims` and audit tables during disaster recovery so idempotency records are never lost.

---

## 5. Observability & Troubleshooting

- **API & Worker Logs**: `docker compose logs -f api worker`
- **Failing Source Backoff**: When an upstream data source fails repeatedly during scheduled drift scans, `worker` automatically applies exponential backoff (`backoff_minutes`) and logs `consecutive_failures` to prevent log storms. Fix the upstream connectivity/credentials and trigger a manual scan to clear backoff.
- **Structured Upstream Errors**: Connector errors return `ConnectorErrorCode` (`UPSTREAM_TIMEOUT`, `RATE_LIMITED`, `AUTH_EXPIRED`, `CIRCUIT_OPEN`, `RESOURCE_RETIRED`), localized via `Accept-Language`.
