# Agent 与运行端接入指南

<p><a href="../agent-integration.md">English</a> | <strong>简体中文</strong></p>

onto-pulse 同时支持 **消费侧 Agent 接入** 与 **建模/评测侧自带运行端（BYO Agent Runtime）**：

| 使用目标 | 接入方式 | 凭据类型 |
| --- | --- | --- |
| 查询数据、检索 Playbook/Wiki、核对出处、提交反馈 | `ontopulse` CLI 或工作空间 HTTP / Stdio MCP | 消费凭据（支持表/列/行级范围限制） |
| 预演、提交或追踪受控写动作 | CLI 或已显式开启动作权限的 MCP | 动作授权申请人凭据（审批人须使用独立身份） |
| 委派本体挖掘、语义审查或评测诊断修复 | 本机运行端守护进程（`ontopulse daemon`） | 运行端专用密钥（领取任务后换发短期任务令牌） |

---

## 1. 安装本机 CLI 与自动同步 Agent Skills

使用 Python 3.12 与 `uv` 安装本机 CLI：

```bash
cd backend
uv sync --frozen --python 3.12
source .venv/bin/activate
ontopulse --help
```

保存连接配置（仅在本机匿名开发环境可省略 `--key-stdin`）：

```bash
ontopulse --profile demo setup \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --lang zh \
  --key-stdin
```

配置文件保存在 `~/.ontopulse/profiles/demo/config.json`（权限 `0600`），请勿共享给他人。

### 统一初始化向导与自动同步本地 Agent Skills
直接执行 `ontopulse setup` 即可在单一流程内完成服务地址、工作空间、访问密钥、语言偏好、连通性校验、MCP 接入配置输出，并**自动安装并保持同步**三份版本化 Agent Skill 到本机常见 AI 运行时目录（Claude Code、Codex、Antigravity、Cursor、OpenCode）：

- **`onto-consume`**：渐进式消费指南（`resolve` → `playbook` → `schema views/discover/show/wiki` → `query object/relation/operator` → `exec`）。
- **`onto-mine`（L1 + L2 统一挖掘流水线）**：强制先执行 Stage 1 确定性结构基线提取（`ontopulse mine baseline --out baseline.json`）0 幻觉拿到 100% 表/列/主键/PII/ORM 与外键关系及 P0 漂移冲突，再执行 Stage 2 深度源码/文档/样本挖掘，补齐状态机与业务校验规则、治理指标、只读 QueryOperator、Concept Wiki 与完整 Playbook，合并为单一提案（`mining_mode: "agent_l1_l2"`）提交评审。
- **`onto-eval`**：评测诊断、失败归因（`cli_design` / `data_surface` / `agent_usage`）与最小修复提案流程。

随时重新运行引导或手动安装 Skills：

```bash
ontopulse setup                                   # 交互式一站引导配置
ontopulse skill install --target all --mode all   # 安装到全部主流本地 Agent 目录
ontopulse daemon status                           # 查看检测到的本机 Agent CLI
```

---

## 2. 通过 MCP 接入

### 工作空间 HTTP MCP（推荐远程或共享 Agent 使用）

每个工作空间均提供独立的 Streamable HTTP MCP 端点：

```text
http://localhost:8000/api/v1/namespaces/<workspace>/mcp
```

在请求头传入 `Authorization: Bearer <grant_key>`（可选传入 `Accept-Language: zh` 或 `en`）。客户端配置示例：

```json
{
  "mcpServers": {
    "onto-pulse": {
      "url": "http://localhost:8000/api/v1/namespaces/adventure-works/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_CONSUMER_GRANT_KEY",
        "Accept-Language": "zh"
      }
    }
  }
}
```

### 本机 Stdio MCP

适用于本地桌面 MCP 客户端直连模式：

```json
{
  "mcpServers": {
    "onto-pulse-stdio": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/onto-pulse/backend", "ontopulse-mcp"],
      "env": {
        "ONTOPULSE_WORKSPACE": "adventure-works",
        "ONTOPULSE_GRANT_KEY": "YOUR_CONSUMER_GRANT_KEY",
        "ONTOPULSE_LANG": "zh"
      }
    }
  }
}
```

> 通用消费凭据默认关闭 MCP 写动作权限，须在 **平台设置 → 访问与授权** 中为特定凭据显式开启。

---

## 3. 接入自有 Agent Runtime（Codex / Claude Code / 自定义运行端）

onto-pulse 不绑定封闭的内置 Agent，你可以直接将本机已有的 Codex、Claude Code 或自定义运行端挂载为**本体挖掘与评测诊断执行节点**：

1. 在工作台进入 **平台设置 → Agent 运行端**，签发一把 **运行端密钥**。
2. 在开发机或独立运行账号下启动守护进程：

```bash
# 接入 OpenAI Codex CLI
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime codex \
  --key-stdin

# 接入 Claude Code CLI
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime claude \
  --key-stdin

# 接入自定义脚本/运行端
ontopulse daemon start \
  --url http://localhost:8000 \
  --workspace adventure-works \
  --runtime custom \
  --command "python my_agent_runner.py" \
  --key-stdin
```

### 运行端任务安全隔离
- 守护进程通过 PostgreSQL `FOR UPDATE SKIP LOCKED` 租约领取队列中的挖掘或评测任务。
- 每个任务仅获得隔离的短期 `ONTOPULSE_TASK_TOKEN` 与 `ONTOPULSE_TASK_ID`，绝不向子进程泄露本机 `~/.ontopulse` 中的个人密钥。
- 运行端提交的所有变更均落为 `DRAFT` 草案，必须经过人工冲突裁决与 Savepoint 沙箱试算方可发布。

---

## 4. 常用消费核验命令

```bash
# 治理口径快路径
ontopulse --profile demo resolve "待核查客户数是多少？" --compact

# 渐进式查看视角、目录、对象与概念 Wiki
ontopulse --profile demo schema views --compact
ontopulse --profile demo schema discover --compact
ontopulse --profile demo schema show QualityCase --compact
ontopulse --profile demo schema wiki QualityCase --kind object

# 对象实例查询与分页
ontopulse --profile demo query object QualityCase \
  --fields id,case_code,purchase_line_id --limit 20 --compact
```
