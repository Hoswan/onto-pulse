# Alert RCA Dual-Mode Benchmark (`tests/fixtures/incident.md`)

本示例演示 **onto-pulse 双模式演进（方向 A）** 的完整运行态多跳排障能力，复现典型复杂 SRE 场景：**「慢查询缺失索引导致 `CONNECTOR_UPSTREAM_TIMEOUT` 告警」**（跨 5 跳异构数据源：CMDB DuckDB + 无 OpenAPI 的内部日志 POST 接口 + 桥表多跳遍历 + 受控非金额运维动作 + 多轮轨迹 Rubric 评测）。

## 验证的核心能力

1. **Entity vs Observation 二元建模 + 查询契约 (`query_contract_json`)**：
   - `AppLog` 声明为 `observation`，强制 `required_inputs: ["app_name"]` 与 `required_input_groups: [{"mode": "any_of", "fields": ["start_time", "trace_id"]}]`。
   - 缺参调用自动返回结构化 `MISSING_REQUIRED_INPUT` 及可操作建议，不再返回黑盒空结果。
2. **免 OpenAPI 声明式 `POST` 查询连接器**：
   - 支持 `body_template`（`{{app_name}}` / `{{start_time}}`）、`items_path` 嵌套数组提取与远程参数下推。
3. **11 算子过滤引擎**：
   - 支持 `eq`、`ne`、`in`、`contains`、`starts_with`、`like`、`gt`、`gte`、`lt`、`lte`、`is_null`，可下推字段自动下推、其余透明内存过滤。
4. **实例级双向关系图遍历 (`query relation` / `onto_query_relation`)**：
   - `ALERT_BELONGS_TO_APP`（`foreign_key`）
   - `APP_HAS_TABLE`（`resolver` 桥表 `AppDbBinding`，支持正向与反向遍历）
   - `APP_HAS_RELEASE`（从 `join_hint` 自动推断）
5. **Semantic Views (`schema views` / `--view`) 与自动化 Capability Probe**：
   - `alert-rca` 视角仅暴露 5 个排障核心对象，避免大本体上下文爆炸。
6. **通用非金额运维动作 (`mode="generic"`) + 参数护栏 (`block` / `warn`)**：
   - 无需绑定 `summarize` 财务方案，即可执行限流动作的静态参数护栏、独立审批与回执对账。
7. **多轮 AgentTrace Rubric 评测 (`eval grade-trace`)**：
   - 评测定因、定界、证据防幻觉、盲测完整性，并将失败自动归因至 `cli_design` / `data_surface` / `agent_usage`。

## 运行方式

```bash
cd backend
uv run pytest tests/test_dual_mode_runtime_investigation.py -vv
```
