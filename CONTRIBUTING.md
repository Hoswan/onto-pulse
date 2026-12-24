# Contributing to onto-pulse

<p><strong>English</strong> | 中文说明见文末</p>

Thank you for considering contributing to **onto-pulse**! Please read our [Code of Conduct](CODE_OF_CONDUCT.md) before participating.

## Development Setup

### Prerequisites
- Python 3.12 & [`uv`](https://docs.astral.sh/uv/)
- Node.js 22 & `pnpm` 10
- PostgreSQL 17 with `pgvector` and `pg_trgm` extensions (or Docker with Compose)

### Local Environment

```bash
# 1. Start a disposable local PostgreSQL 17 instance
make up-db

# 2. Install backend and frontend dependencies
make setup

# 3. Run database migrations
make migrate

# 4. Run services in separate terminals
make api
make worker
make web
```

> Point `DATABASE_URL` and `DATABASE_URL_SYNC` at a disposable development/test database before running tests. Test suites create temporary namespaces and background jobs.

## Verification Checklist

Before opening a pull request, run:

```bash
make lint        # ruff check src tests
make typecheck   # pyright src && pnpm build
make test        # uv run pytest -v
```

For changes affecting federated execution, authorization, approvals, or release gates, also run the isolated end-to-end replay:

```bash
bash tests/fixtures/cold_chain/replay.sh
```

## Coding & Contribution Guidelines

1. **Bilingual UI & Docs**: User-facing Studio UI strings should use `useI18n()` (`tr(zh, en)` in `frontend/src/i18n.tsx`). User-facing structured backend errors should use `tr(zh, en)` from `ontopulse.core.i18n`. New user-facing features should update both English (`docs/*.md`, `README.md`) and Simplified Chinese (`docs/zh-CN/*.md`, `README.zh-CN.md`) documentation.
2. **Database Migrations**: Any ORM change in `backend/src/ontopulse/models/orm.py` must include a tested Alembic migration (`uv run alembic check` must pass) covering `upgrade`, `downgrade`, and backup compatibility.
3. **Synthetic Fixtures Only**: Never commit secrets, real customer records, internal hostnames, or absolute local machine paths in tests, docs, or logs.
4. **Pull Requests**: Include a clear problem statement, reproduction steps or test cases, and expected behavior.

---

## 中文贡献说明

欢迎参与 **onto-pulse** 开源共建！提交代码或文档前请先阅读[行为准则](CODE_OF_CONDUCT.md)：

1. **环境准备**：安装 Python 3.12、`uv`、Node.js 22、`pnpm` 10 与 PostgreSQL 17（含 `pgvector` / `pg_trgm`），运行 `make up-db && make setup && make migrate`。
2. **提交前校验**：请务必通过 `make lint`、`make typecheck` 与 `make test`；涉及执行、权限、审批或发布门禁的改动请额外运行 `bash tests/fixtures/cold_chain/replay.sh`。
3. **双语规范**：前端界面文案统一使用 `useI18n()`（`tr(zh, en)`），后端面向 Agent/用户的结构化提示使用 `ontopulse.core.i18n.tr`，文档变更请同步更新 `docs/`（英文）与 `docs/zh-CN/`（中文）。
4. **脱敏要求**：所有示例、单测与日志均须使用合成数据，严禁包含真实业务数据、密钥或本机绝对路径。
