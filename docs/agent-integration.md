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

如果服务已启用认证，在「本体工作台 → Agent 接入」签发消费凭据。改用下面的命令保存配置，按提示输入密钥。配置写入当前用户的 `~/.ontopulse/profiles/demo/config.json`。不要共享该文件。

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

在「平台设置 → 助手与运行端」生成运行端密钥。使用独立操作系统账号和专用工作目录，仅提供任务需要的资料。确保 `ontopulse` 和已完成登录的 Agent CLI 在该账号的 `PATH` 中。

```bash
ontopulse --profile agent setup --url http://localhost:8000 --workspace oms-demo --key-stdin
ontopulse --profile agent daemon status
ontopulse --profile agent daemon start
```

`daemon status` 查看本机能发现的运行端。`daemon start` 注册运行端并持续领取任务。回到决策台确认助手在线，再发起建立计算方案或评测诊断任务。任务产出交由负责人评审和发布。

若要使用自己的包装程序，启动守护进程前设置 `ONTOPULSE_CUSTOM_RUNTIME_CMD`。程序从最后一个命令行参数读取任务提示，通过以下环境变量使用短期身份调用 CLI。

| 环境变量 | 用途 |
| --- | --- |
| `ONTOPULSE_SERVER_URL`、`ONTOPULSE_WORKSPACE` | 指向本次任务的服务与空间 |
| `ONTOPULSE_TASK_ID`、`ONTOPULSE_TASK_TOKEN` | 绑定任务和授权范围，禁止打印令牌 |

标准输出最后一行须为 JSON，包含简短的 `summary` 和本任务实际生成的 `changeset_id` 或 `eval_run_id`。没有新增内容的挖掘任务可以返回 `{"no_changes":true,"summary":"已覆盖现有口径"}`。服务端核对产物归属。实现细节见[运行端守护进程](../backend/src/ontopulse/cli/daemon.py)和[内置任务指引](../backend/src/ontopulse/cli/skills.py)。
