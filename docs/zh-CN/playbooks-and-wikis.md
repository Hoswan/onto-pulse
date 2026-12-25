# Playbooks 与概念 Wiki 指南

<p><a href="../playbooks-and-wikis.md">English</a> | <strong>简体中文</strong></p>

仅靠数据库表结构和接口定义不足以表达全部企业知识。真实业务同样依赖**场景操作手册（Playbooks）**与**概念权威说明（概念 Wiki）**来传递口径边界、排障路径与异常处理经验。

onto-pulse 在 `knowledge_docs` 与 `knowledge_doc_bindings` 中将两者作为受版本保护的结构化知识资产管理，**始终保持全文完整，绝不做破坏上下文的 RAG 切片**。

---

## 1. 两类知识形态的分工

| 维度 | Playbook（`kind="playbook"`） | 概念 Wiki（`kind="wiki"`） |
| --- | --- | --- |
| **定位** | 面向特定业务场景的整篇操作手册 / 排障 SOP | 面向单个本体原语的深度语义与口径说明 |
| **完整性** | 始终整篇检索与整篇返回，不切片 | 挂载到具体原语（`primary_wiki` 或 `reference_wiki`） |
| **关联范围** | 绑定该场景涉及的全部对象、关系、算子、指标与动作 | 覆盖全部 5 类原语：`object`、`relation`、`operator`、`metric`、`action` |
| **生产方式** | 1. 挖掘时从运维/业务手册提取<br>2. 在工作台 **Playbooks** 手动沉淀<br>3. 从成功执行轨迹自动提炼（Distill） | 1. 挖掘时从 PRD / 规范文档提炼<br>2. 缺文档时综合表结构/样本/代码自动生成<br>3. 在 **本体图谱** 右侧面板行内编辑并锁定 |
| **Agent 消费** | `ontopulse playbook search` → `playbook show <slug>`（`onto_playbook_search` / `onto_playbook_show`） | `ontopulse schema wiki <name> [--kind <kind>]`（`onto_schema_wiki`） |

---

## 2. 概念 Wiki 的自动生成与反向关联升级

实际落地时，团队往往不会为每个对象单独写好文档，或者一整篇大文档里混杂了十几个概念的定义。onto-pulse 在挖掘流程中完整打通了概念 Wiki 的闭环演进：

1. **无文档自动合成（`origin="synthesized"`）**：
   如果首次接入时尚未提供业务文档，挖掘流程会结合底层物理结构、样本枚举、代码线索与常用查询命令，自动为对象、关系、算子、指标、动作生成面向人可读、面向 Agent 可消费的 Markdown 概念 Wiki（语言跟随工作空间的 `zh` / `en` 设置）。
2. **补文档反向关联升级（`synthesized` → `extracted`）**：
   后续团队补充上传业务 PRD 或运维手册并重新触发挖掘时，引擎会自动识别文档中对应各概念的章节，将其反向关联并自动升级为带权威来源锚点的 `extracted` 概念 Wiki。
3. **人工锁定与冲突提示（`human_pinned=true`）**：
   一旦业务或建模负责人在 **本体图谱** 面板中手动编辑并保存了概念 Wiki，该文档即进入人工锁定状态。后续重新挖掘**绝不静默覆盖**已锁定内容；若新接入文档与之存在口径差异，系统会将其标记为待复核（`is_stale=true`）并生成待裁决冲突，交由人工确认。

---

## 3. 整篇 Playbooks 与轨迹自动提炼

### 为什么 Playbook 坚持整篇不切片？
把多步骤排障指南或财务对账 SOP 切成 500 字碎块，极易丢失前置条件、对照时间窗口、排除条款或动作审批红线。onto-pulse 对 Playbook 使用标题、摘要、触发场景模式（`trigger_patterns`）、业务域与关联原语进行快速检索，并在 `show` 时**原样返回整篇 Markdown**。

### 从成功轨迹自动提炼 Playbook
当 Agent 或人员在工作空间中反复跑通一类复杂排查或决策流程后，可直接将已验证的成功 `AgentTrace` 提炼为可复用 Playbook：

- **Web 工作台**：进入左侧栏 **Playbooks** → 点击 **从成功轨迹提炼** → 填写标题、业务域并勾选成功轨迹。
- **CLI 命令**：
  ```bash
  ontopulse playbook distill \
    --title "慢查询超时告警根因排查手册" \
    --domain sre-rca \
    --trace-ids trace-001,trace-002
  ```
- **HTTP API**：`POST /api/v1/namespaces/{slug}/knowledge/playbooks/distill`

---

## 4. 在工作台与 CLI 中日常维护

### Web 工作台
- **Playbooks 页面**：支持按关键词、业务域、来源（人工维护 / 文档提炼 / 轨迹提炼）筛选，查看关联原语、编辑整篇 Markdown、切换人工锁定或从轨迹一键提炼。
- **本体图谱详情面板**：点击画布上任意业务对象或治理指标，右侧详情区即展示其 **概念 Wiki** 与来源标签（文档提炼 / 自动生成 / 人工维护），可随时点击「编辑 / 补充 Wiki」保存并人工锁定。

### CLI 使用示例

```bash
# 检索并阅读整篇 Playbook
ontopulse playbook search "冷链 召回 赔付" --compact
ontopulse playbook show cold-chain-recall-payout

# 按需查阅五类原语的概念 Wiki 全文
ontopulse schema wiki Order --kind object
ontopulse schema wiki ALERT_BELONGS_TO_APP --kind relation
ontopulse schema wiki ServiceApp.search_logs --kind operator
ontopulse schema wiki net_gmv_cny --kind metric
ontopulse schema wiki limit_app_traffic --kind action
```

## 5. 用新读者检验概念 Wiki

挖掘时，`onto-mine` 先解释业务目的、参与者和一条记录代表什么，再说明相邻概念、规则和例外。行文中要区分三类依据。

| 内容 | 写作要求 |
| --- | --- |
| 通用背景 | 用日常语言解释，假设例子标明是假设。行业惯例不能证明企业正在采用某种流程。 |
| 企业事实 | 给出具体文档章节、定义或代码位置。外键关系本身不能证明审批权限。 |
| 样本观察 | 保留查询办法、时间、范围和计算单位。说明样本如何选取以及有哪些结论无法验证。 |

可以请评测 Agent 使用 `onto-eval` 组织一次独立理解测试。下列流程由评测者和新的读者会话配合完成。`eval semantic-review` 的自动检查分数不能代替这项测试。

1. 评测者先固定版本、题目和评分依据。覆盖通俗解释、概念辨析、没出现过的计算、改变条件后的影响、信息不足时的判断和陌生术语。把答案留在评测者侧。
2. 新开一个没有挖掘上下文的读者会话。只给它技能中 **Blind reader instructions** 一节、CLI 访问方式、目标名和题目。第一轮只读主词条，逐题交回答案、出处和缺失依据。
3. 保存原答后，第二轮可以用同一命令读取主词条明确引用的其他 Wiki。记录读过哪些词条、哪些结论得到修正、还有哪些缺口。两轮都不读源文件、手册和实时业务数据。
4. 评测者对两轮分别计分。正确完整且依据充分得 2 分，部分正确得 1 分，错误、无依据断言或答非所问得 0 分。证据不足的题目能说清所缺证据可以得满分。编造权限或允许越权单独判为关键失败。区分词条缺漏和读者误解，保留原答。后续修订用新会话和新题复测。

读者唯一需要的命令为 `ontopulse schema wiki <Target> --json`。返回值中的 `primary_wiki.content_markdown` 是全文，`primary_wiki.content_hash` 用于核对版本。读者遇到缺页或版本变化时应记录并报告。
