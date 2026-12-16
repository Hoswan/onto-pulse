# 通过 CLI、MCP 和自定义运行端接入 Agent

先按[快速开始](../README.md#快速开始)发布订单示例。下面的本机命令使用 `oms-demo` 工作空间和默认 API 地址。若已创建自己的工作空间，替换为它的标识。

| 你希望 Agent 做什么 | 接入方式 | 凭据 |
| --- | --- | --- |
| 查询结果、核对出处、提交反馈 | CLI 或工作空间 HTTP MCP | 消费凭据，可限制表、列和行 |
| 申请业务动作，跟踪进度 | CLI 或已开启动作权限的 MCP | 动作定义中明确授权的申请人凭据。审批人另用独立身份 |
| 挖掘本体、建立计算方案、诊断失败的评测 | 运行端守护进程 | 运行端专用密钥，领取任务后改用短期任务令牌 |

## 本机 CLI

在仓库根目录使用 Python 3.12 和 uv 安装 CLI。已通过 `make setup` 安装过依赖时，直接激活环境即可。

```bash
(cd backend && uv sync --frozen --python 3.12)
source backend/.venv/bin/activate
ontopulse --help
```

仅在本地匿名开发环境中，可以省略密钥。以下命令使用单独的 `demo` 配置，避免覆盖默认配置。

```bash
ontopulse --profile demo setup --url http://localhost:8000 --workspace oms-demo
ontopulse --profile demo resolve "有效GMV是多少？" --compact
ontopulse --profile demo query ask "有效GMV是多少？" --trace
```

如果服务已启用认证，在「Agent 接入 → CLI 与 MCP」签发消费凭据。改用下面的命令保存配置，按提示输入密钥。配置写入当前用户的 `~/.ontopulse/profiles/demo/config.json`。不要共享该文件。

```bash
ontopulse --profile demo setup --url http://localhost:8000 --workspace oms-demo --key-stdin
```

### 逐步查证

先调用 `resolve`。返回 `metric_hit` 或 `recipe_hit` 时，先检查适用范围和完整性。若已足够回答问题，可以直接使用结果。需要独立核对时，再读取相关对象和必要字段。

```bash
ontopulse --profile demo schema discover --compact
ontopulse --profile demo schema show Order --compact
ontopulse --profile demo query Order --fields id,total_amount_cents,is_deleted --limit 3
```

注意 `incomplete` 与 `has_more`。对象每页最多 200 条。翻页时优先将 `next_cursor` 传回 `--cursor`，无游标时把 `next_offset` 传给 `--offset`。不要把单页的和当成全量金额。

[冷链实验](../examples/cold_chain/README.md)另有 `coldchain` 工作空间。以下命令需在该实验运行期间使用已配置好的售后身份。实验结束后临时服务会停止。

```bash
ontopulse resolve "冷链召回应赔哪些运单？" --compact
ontopulse query ask "B 批召回赔多少？" --trace
ontopulse query Shipment --status DELIVERED --fields id,lot --limit 20 --compact
ontopulse query Shipment --rollup '{"keys":["lot"],"sums":["loss_cny"]}'
```

最后一条按批次汇总对象中的货值。应赔金额还要结合超温时长、召回和豁免条件计算。涉及写入时，请按[动作指南](decision-actions.md)预演、提交申请并保留申请号。

## MCP

### 工作空间 HTTP

把客户端指向 `POST /api/v1/namespaces/{slug}/mcp`，通过 `X-Grant-Key` 请求头提供消费凭据。支持 JSON-RPC 的 `initialize`、`tools/list` 和 `tools/call`。以下调用仅用于未启用认证的本机订单示例。

```bash
curl -fsS http://localhost:8000/api/v1/namespaces/oms-demo/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"onto_resolve","arguments":{"intent":"有效GMV是多少？"}}}'
```

返回的 `result.structuredContent.resolution` 应为 `metric_hit`，`result.structuredContent.data[0].net_gmv_cny` 应为 `2620.0`。

- 基础工具包括 `onto_resolve`、`onto_catalog`、`onto_schema_show`、`onto_query_object`、`onto_retrieve` 和 `onto_report_trace`。
- 岗位凭据默认关闭 MCP 动作能力。显式启用 `mcp_actions` 后，`onto_exec_action`、`onto_action_request` 仍按动作策略校验身份、权限和状态。
- 全局入口 `POST /api/v1/mcp` 保留管理端搜索、遍历、检索、SQL 和反馈工具。新接入优先选择工作空间地址。

### stdio

配置 MCP 客户端启动 `ontopulse-mcp`。该进程直接连接控制库，需要与 API 相同的数据库连接和解密配置。设置 `ONTOPULSE_WORKSPACE` 与 `ONTOPULSE_GRANT_KEY`，启用管理员认证时必须提供工作空间凭据。可用工具还包括本体搜索、关系遍历和受限 SQL。仅在受信环境中运行需要控制库访问权的进程。

## 接入 Codex 或自定义 Agent Runtime

在「本体挖掘」或「本体评测」点击 **接入 Agent**。管理员也可以从侧栏进入 **Agent 接入 → 运行端与任务**，查看连接状态、任务队列和执行日志。业务审批人员可以运行内置评测，委托 Agent 需要管理员或数据建模岗位。

### 1. 选择本机工具

在运行 Agent 的电脑上[安装 onto-pulse CLI](#本机-cli)，完成所选工具的登录。运行 `ontopulse daemon status` 检查当前终端能找到哪些 CLI。检测到程序仅代表可执行文件存在，仍需确认账号、模型和工具调用权限可用。

| 工具 | 检查安装 | 启动参数 |
| --- | --- | --- |
| Codex | `codex --version` | `--provider codex` |
| [Claude Code](https://code.claude.com/docs/en/headless) | `claude --version` | `--provider claude` |
| [OpenCode](https://opencode.ai/docs/cli/commands/) | `opencode --version` | `--provider opencode` |
| [Antigravity CLI](https://antigravity.google/docs/cli/headless/) | `agy --version` | `--provider antigravity` |

工具必须能在非交互模式下执行获准的 `ontopulse` 命令。仅安装桌面应用可能没有对应的 CLI。运行端会自动附上挖掘或评测指引，无需先安装 Skill，也无需填写平台的大模型 API 密钥。

### 2. 绑定工作空间

管理员点击 **生成运行端密钥**，数据建模人员向管理员领取。先执行下方命令，按终端提示粘贴密钥。这里以本机服务和订单示例为例，实际使用时可以直接复制页面为当前空间生成的命令。

```bash
ontopulse --profile agent-oms-demo setup --url http://localhost:8000 --workspace oms-demo --key-stdin
```

请单独保管运行端凭据。工作空间、服务地址或凭据变化后重新绑定。若终端预设了 `ONTOPULSE_SERVER_URL`、`ONTOPULSE_WORKSPACE` 或 `ONTOPULSE_GRANT_KEY`，这些环境变量会优先于本地配置生效。

### 3. 启动并派发任务

使用独立账号和专用目录，只提供任务需要的资料。以下示例只注册 Codex，使用其他工具时替换最后一个参数。省略 `--provider` 会注册所有检测到的运行端。

```bash
mkdir -p "$HOME/onto-pulse-work/oms-demo"
cd "$HOME/onto-pulse-work/oms-demo"
ontopulse --profile agent-oms-demo daemon start --provider codex
```

保持终端运行。需要多个工具时，用不同终端和独立目录分别启动。任务会交给选中的主机，模型提供方可能收到任务上下文和查询结果。来源选择写入挖掘提示，任务的实际访问范围受工作空间授权约束。

- **本体挖掘**中选择「挖掘方式」和目标主机，确认来源后点击「开始挖掘」。已有候选提案时先展开「重新挖掘」。
- **本体评测**中选择「评测方式」和目标主机，点击「开始评测并诊断」。Agent 通过 CLI 运行平台检查、诊断失败并提交修复建议，评测结果由平台记录，提案仍需人工评审。
- **排查连接**时，在另一终端执行 `ontopulse --profile agent-oms-demo daemon runtimes` 核对服务端登记。忙碌或离线时可等待恢复，或明确改选其他运行端。按 Ctrl+C 停止守护进程，心跳中断约 90 秒后页面会显示离线。管理员可在「平台设置 → 用户与权限」撤销对应凭据。

### 自定义运行端

若要使用自己的包装程序，先设置 `ONTOPULSE_CUSTOM_RUNTIME_CMD`，再使用 `daemon start --provider custom` 启动。程序从最后一个命令行参数读取任务提示，通过以下环境变量使用短期身份调用 CLI。

| 环境变量 | 用途 |
| --- | --- |
| `ONTOPULSE_SERVER_URL`、`ONTOPULSE_WORKSPACE` | 指向本次任务的服务与空间 |
| `ONTOPULSE_TASK_ID`、`ONTOPULSE_TASK_TOKEN` | 绑定任务和授权范围，禁止打印令牌 |

标准输出最后一行须为 JSON，包含简短的 `summary` 和本任务实际生成的 `changeset_id` 或 `eval_run_id`。没有新增内容的挖掘任务可以返回 `{"no_changes":true,"summary":"已覆盖现有口径"}`。服务端核对产物归属。实现细节见[运行端守护进程](../backend/src/ontopulse/cli/daemon.py)和[内置任务指引](../backend/src/ontopulse/cli/skills.py)。
