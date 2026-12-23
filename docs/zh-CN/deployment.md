# 生产部署与运维指南

<p><a href="../deployment.md">English</a> | <strong>简体中文</strong></p>

本指南介绍在团队协作与生产环境中部署、加固、备份与升级 **onto-pulse** 的最佳实践。接入真实业务数据前请同时阅读 [SECURITY.md](../../SECURITY.md)。

---

## 1. 服务拓扑

标准部署包含四个核心组件：

| 服务 | 容器 / 进程 | 职责 |
| --- | --- | --- |
| **PostgreSQL 17** | `postgres`（含 `pgvector` 与 `pg_trgm`） | 控制数据库，存储工作空间、本体定义、映射、版本快照、Playbooks/Wiki、动作声明与审计日志 |
| **API 服务** | `api`（`uvicorn ontopulse.main:app`） | REST API、Workspace HTTP MCP、决策台与查询引擎、Savepoint 试算与发布 |
| **后台 Worker** | `worker`（`ontopulse-worker`） | 定时源端漂移巡检、失效源指数退避、`retire_at` 退场巡检、获批动作自动续办（`--resume`） |
| **Web 工作台** | `web`（Nginx + 静态 SPA） | 中英文双语前端界面，同源反向代理 `/api/*` 至 API 服务 |
| *（可选）***BYO 运行端守护进程** | `ontopulse daemon start` | 外挂在本机或独立节点的 Agent 执行器，通过 Codex/Claude/自定义运行端执行挖掘与评测任务 |

---

## 2. 生产安全配置清单

复制 `.env.example` 为 `.env`，并在对外提供服务前加固所有密钥与网络边界：

```bash
ONTOPULSE_ENV=production
ONTOPULSE_SECRET_KEY=<高熵64字节随机密钥>
ONTOPULSE_ADMIN_TOKEN=<高熵管理员令牌>
ONTOPULSE_DATABASE_URL=postgresql+asyncpg://ontopulse:<强密码>@postgres:5432/ontopulse
ONTOPULSE_DATABASE_URL_SYNC=postgresql+psycopg://ontopulse:<强密码>@postgres:5432/ontopulse
```

### 必备安全控制项
1. **妥善保管加密密钥**：`ONTOPULSE_SECRET_KEY` 用于派生加密存储 `DataSource` 凭证与 `decision_token` 的 Fernet 密钥，请纳入 KMS / 密钥库并与控制库同步备份；单独更换该密钥会导致已有数据源连接无法解密。
2. **关闭匿名管理**：生产环境必须设置 `ONTOPULSE_ENV=production` 与非空 `ONTOPULSE_ADMIN_TOKEN`，并为建模人员、治理负责人、消费者和审批人签发独立工作空间凭据（或接入 OIDC）。
3. **HTTPS 与同源部署**：在 `web` 入口终止 TLS，保持前端与 `/api/*` 同源；将 `api` 与 `postgres` 部署在内网隔离区。
4. **最小权限数据源账号**：只读查询数据源统一使用专用只读账号；写动作目标系统单独注册最小权限写凭据。
5. **模型数据边界**：若配置可选外部模型或连接外部 BYO Agent Runtime，请将模型服务商视为提示词与样本数据的接收方；运行端守护进程应运行在受限出网权限的独立系统账号下。

---

## 3. 使用 Docker Compose 部署

```bash
# 构建并启动全部服务
docker compose up -d --build --wait

# 验证容器健康状态
docker compose ps
curl -fsS http://127.0.0.1:8000/health
```

### 执行数据库迁移

Compose 启动 `api` 时会自动执行迁移，多副本滚动升级前也可显式预执行：

```bash
docker compose exec -T api uv run --no-sync alembic upgrade head
docker compose exec -T api uv run --no-sync alembic check
```

---

## 4. 备份、恢复与升级

### 升级前检查清单
1. **核对在途动作申请**：升级前检查所有待审批或待核实（`pending_verification`）的动作请求，详见 [受控业务动作指南](../decision-actions.md)。
2. **备份控制库与密钥**：
   ```bash
   pg_dump "$ONTOPULSE_DATABASE_URL_SYNC" --format=custom --file="ontopulse-$(date +%F).dump"
   ```
   同时备份 `ONTOPULSE_SECRET_KEY` 以及本地上传文档目录。
3. **协同升级**：请同步升级 `api`、`worker`、`web`、CLI 与 MCP 客户端，确保接口与动作契约版本一致。
4. **执行迁移与健康检查**：
   ```bash
   docker compose up -d --build api worker web
   docker compose exec -T api uv run --no-sync alembic upgrade head
   curl -fsS http://127.0.0.1:8000/health
   ```

### 本体版本回滚 vs 控制库灾难恢复
- **本体版本回滚**：在工作台或 API 恢复历史 `OntologyRevision` 会原子回滚 8 张本体定义表并校验物理映射有效性，但**不会**撤销已经发送到外部业务系统的写操作。
- **控制库恢复**：灾备恢复时务必保留 `action_claims` 与审计日志表，确保防重发记录不丢失。

---

## 5. 可观测性与常见排查

- **查看实时日志**：`docker compose logs -f api worker`
- **失效源自动退避**：当某上游数据源在定时巡检中连续失败时，`worker` 会自动启用指数退避（日志中记录 `backoff_minutes` 与 `consecutive_failures`），防止死循环刷屏。修复上游网络或凭证后，在工作台手动触发一次扫描即可恢复正常周期。
- **结构化错误定位**：所有连接器异常均标准化为 `ConnectorErrorCode`（如 `UPSTREAM_TIMEOUT`、`RATE_LIMITED`、`AUTH_EXPIRED`、`CIRCUIT_OPEN`、`RESOURCE_RETIRED`），并随 `Accept-Language` 返回中/英文排障建议。
