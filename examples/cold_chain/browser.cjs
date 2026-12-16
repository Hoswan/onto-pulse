// Use the compiled Studio on the loopback lab origin. All API requests reach FastAPI unchanged.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const data = JSON.parse(fs.readFileSync(0, "utf8"));
const root = path.resolve(__dirname, "../../frontend/dist");
const lab = process.env.ONTOPULSE_SERVER_URL;
assert.equal(new URL(lab).hostname, "127.0.0.1");
const file = (name) => path.join(process.env.R, "results", name + ".png");
const button = (p, name) => p.getByRole("button", { name, exact: true });
const errors = [];
async function signIn(browser, key) {
  const page = await browser.newPage({ viewport: { width: 1360, height: 980 } });
  page.setDefaultTimeout(9000);
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== lab) return route.abort();
    if (u.pathname.startsWith("/api/")) return route.continue();
    if (u.pathname === "/") return route.fulfill({ path: path.join(root, "index.html") });
    if (/^\/assets\/[\w.-]+$/.test(u.pathname)) return route.fulfill({ path: path.join(root, u.pathname) });
    return route.abort();
  });
  await page.goto(lab);
  await page.getByLabel("登录密钥").fill(key);
  await button(page, "进入工作台").click();
  await button(page, "我的待办").waitFor();
  return page;
}
async function configure(browser) {
  const a = data.action;
  const admin = await signIn(browser, process.env.ONTOPULSE_ADMIN_TOKEN);
  const nav = admin.getByRole("navigation", { name: "主导航" });
  await button(nav, "本体图谱").click();
  await button(admin, "实时数据核验").waitFor();
  const node = admin.locator(".react-flow__node").first();
  await node.hover();
  await admin.getByTitle("刷新图谱元数据").click();
  await node.waitFor();
  await admin.setViewportSize({ width: 390, height: 852 });
  await button(nav, "本体评测").click();
  await button(nav, "本体图谱").click();
  await node.waitFor();
  const canvas = await admin.locator(".living-canvas-pane").boundingBox();
  assert(canvas.width > 280 && canvas.height > 300);
  await admin.setViewportSize({ width: 1360, height: 980 });
  await button(nav, "本体挖掘").click();
  await admin.getByRole("heading", { name: "本体挖掘" }).waitFor();
  await admin.locator("form.mining-options").waitFor({ state: "attached" });
  assert.equal(await admin.getByLabel("挖掘方式", { exact: true }).inputValue(), "");
  await button(admin, "接入 Agent").click();
  const dialog = admin.getByRole("dialog", { name: "接入本机 Agent" });
  for (const provider of ["codex", "claude", "opencode", "antigravity"]) {
    await dialog.getByLabel("选择工具").selectOption(provider);
    const instructions = await dialog.innerText();
    assert.match(instructions, /--workspace coldchain --key-stdin/);
    assert(instructions.includes("daemon start --provider " + provider));
  }
  await button(dialog, "生成运行端密钥").waitFor();
  await button(dialog, "关闭接入说明").click();
  await button(nav, "Agent 接入").click();
  await button(admin, "运行端与任务").waitFor();
  await button(admin, "CLI 与 MCP").waitFor();
  await button(nav, "本体评测").click();
  await button(admin, "接入 Agent").waitFor();
  assert.equal(await admin.getByLabel("评测方式", { exact: true }).inputValue(), "");
  await button(admin, "开始评测").click();
  await admin.getByText(/本体评测完成，6 \/ 6 项通过/).waitFor({ timeout: 30000 });
  await button(admin, "评测场景").click();
  await admin.getByText("新增发布检查").first().waitFor();
  await button(admin, "检索验证").waitFor();
  await button(admin, "业务动作").click();
  await button(admin, "新增动作").click();
  const form = admin.locator("form.action-editor");
  const fill = (key, value) => form.locator(`input[name="${key}"]`).fill(value);
  const select = (key, value) => form.locator(`select[name="${key}"]`).selectOption(value);
  await fill("name", a.name);
  await fill("label", a.display_name);
  await fill("description", a.description);
  await select("data_source_id", a.data_source_id);
  await fill("path", a.binding_spec.path);
  await fill("receipt", a.policy.receipt_field);
  await select("recipe", a.policy.recipe);
  for (const [name, output] of Object.entries(a.policy.bindings)) await fill(output, name);
  for (const rule of a.policy.conditions) {
    await button(admin, "添加条件").click();
    const group = form.locator("fieldset").last();
    await group.getByLabel("范围").selectOption(rule.scope);
    if (rule.scope === "each") await group.getByLabel("字段").fill(rule.field);
    else await group.getByLabel("字段").selectOption(rule.field);
    await group.getByLabel("比较方式").selectOption(rule.op);
    await group.getByLabel(/比较值|允许值/).fill(String(rule.value));
    await group.getByLabel("业务说明").fill(rule.label);
  }
  await form.getByLabel("申请和执行岗位").selectOption("consumer");
  await select("applicant", a.policy.submit_grants[0]);
  await select("reviewer", a.policy.review_grants[0]);
  await admin.setViewportSize({ width: 1360, height: 1800 });
  await admin.locator("main").evaluate((e) => {
    e.scrollTop = 0;
  });
  await admin.screenshot({ path: file("policy") });
  await button(admin, "提交评审").click();
  await admin.getByText(/已提交定义/).waitFor();
  await button(admin, "决策台").click();
  const plans = admin.getByLabel("待确认的方案");
  if (await plans.count()) await plans.selectOption({ label: "业务动作 · " + a.name });
  await admin
    .getByText(/单次赔付不超过/)
    .first()
    .waitFor();
  await button(admin, "试算影响").click();
  await button(admin, "确认发布").click();
  await button(admin.getByRole("dialog"), "确认").click();
  await admin.getByText(/已发布 v7/).waitFor();
  assert.deepEqual(errors, []);
  console.log("Configured action from the workbench and published policy v7");
}
async function main() {
  const browser = await chromium.launch({
    channel: process.env.CHROME_CHANNEL || "chrome",
    headless: true,
  });
  try {
    if (data.action) return await configure(browser);
    const [applicantKey, reviewerKey] = data;
    const user = await signIn(browser, applicantKey);
    const reviewer = await signIn(browser, reviewerKey);
    for (const name of ["本体图谱", "本体挖掘", "本体评测"]) {
      assert.equal(await button(user, name).count(), 0);
    }
    assert.equal(await button(reviewer, "本体挖掘").count(), 0);
    await button(reviewer, "变更评审").waitFor();
    await button(reviewer, "本体评测").click();
    await button(reviewer, "开始评测").waitFor();
    assert.equal(await button(reviewer, "接入 Agent").count(), 0);
    await reviewer.getByLabel("评测记录").waitFor();
    await button(reviewer, "评测场景").click();
    await reviewer.getByText("新增发布检查").first().waitFor();
    await user.getByLabel("业务问题").fill("冷链召回应赔哪些运单？");
    await button(user, "查看结果").click();
    await button(user, "发起赔付").click();
    await user.getByLabel("申请说明（选填）").fill("已核对本批次运单和金额");
    assert.match(await user.locator(".action-confirm").innerText(), /3,100/);
    assert.equal(await user.locator(".desk-answer tbody tr").count(), 3);
    await user.setViewportSize({ width: 1360, height: 1200 });
    await user.screenshot({ path: file("decision") });
    await button(user, "提交审批").click();
    await button(user, "查看我的待办").click();
    await user.getByText("待审批", { exact: true }).first().waitFor();
    assert.equal(await button(user, "批准").count(), 0);
    await button(reviewer, "我的待办").click();
    await button(reviewer, "批准").waitFor();
    assert.equal(await reviewer.locator(".ticket tbody tr").count(), 3);
    await reviewer.setViewportSize({ width: 1360, height: 1100 });
    await reviewer.screenshot({ path: file("review") });
    await button(reviewer, "批准").click();
    await button(reviewer.getByRole("dialog"), "确认").click();
    await reviewer.getByText("已批准，等待申请人执行。").waitFor();
    await button(user, "刷新记录").click();
    await button(user, "确认执行").waitFor();
    await user.setViewportSize({ width: 390, height: 844 });
    await user.reload();
    await button(user, "我的待办").click();
    await button(user, "确认执行").waitFor();
    assert.equal(await user.locator("main").evaluate((e) => e.scrollWidth > e.clientWidth), false);
    await button(user, "确认执行").scrollIntoViewIfNeeded();
    await user.screenshot({ path: file("execution-mobile") });
    await button(user, "确认执行").click();
    await button(user.getByRole("dialog"), "确认").click();
    await user.getByText(/执行成功 · 回执 FIN-/).waitFor();
    await button(reviewer, "平台设置").click();
    const ticket = reviewer.locator('article[data-state="succeeded"]').first();
    await ticket.locator("summary").filter({ hasText: "处理记录" }).click();
    await ticket.locator("summary").filter({ hasText: "核对明细" }).click();
    assert.match(await ticket.innerText(), /FIN-/);
    assert.match(await ticket.innerText(), /售后专员/);
    assert.match(await ticket.innerText(), /财务复核/);
    assert.equal(await reviewer.getByText("已批准，等待申请人执行。").count(), 0);
    await reviewer.setViewportSize({ width: 1360, height: 1450 });
    await reviewer.locator("main").evaluate((e) => {
      e.scrollTop = 0;
    });
    await reviewer.screenshot({ path: file("audit") });
    assert.deepEqual(errors, []);
    console.log(
      "Two browser sessions: decision, submission, approval, mobile execution and receipt passed",
    );
  } catch (e) {
    for (const [i, c] of browser.contexts().entries())
      for (const p of c.pages()) await p.screenshot({ path: file("failure" + i) });
    console.error(errors);
    throw e;
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
