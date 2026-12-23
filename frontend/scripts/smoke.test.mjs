import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, "../src");

test("ReviewWorkbench covers playbook, wiki, operator and has safe fallback", () => {
  const code = fs.readFileSync(path.join(srcDir, "components/ReviewWorkbench.tsx"), "utf8");
  for (const kind of ["playbook:", "wiki:", "operator:", "conflict:", "class:", "metric:", "relation:", "rule:"]) {
    assert.ok(code.includes(kind), `ReviewWorkbench KIND_META missing ${kind}`);
  }
  assert.ok(code.includes("export function getKindMeta"), "ReviewWorkbench must export safe getKindMeta fallback");
  assert.ok(!code.includes("KIND_META[selectedItem.entity_kind]"), "Direct unguarded KIND_META lookup must not exist");
  assert.ok(!code.includes("KIND_META[it.entity_kind]"), "Direct unguarded KIND_META queue lookup must not exist");
});

test("PlaybooksView renders MarkdownText and supports deep-link initialSlug + delete", () => {
  const code = fs.readFileSync(path.join(srcDir, "components/PlaybooksView.tsx"), "utf8");
  assert.ok(code.includes("<MarkdownText content={detail.content_markdown}"), "PlaybooksView must render MarkdownText");
  assert.ok(code.includes("deleteKnowledgeDoc"), "PlaybooksView must support document deletion");
  assert.ok(code.includes("initialSlug"), "PlaybooksView must support initialSlug deep links");
});

test("URL routing helper supports resourceId and focus query deep links", () => {
  const code = fs.readFileSync(path.join(srcDir, "utils/routing.ts"), "utf8");
  assert.ok(code.includes("export function parseRoute"), "parseRoute must exist");
  assert.ok(code.includes("export function buildRoute"), "buildRoute must exist");
  assert.ok(code.includes("resourceId"), "routing must parse & build resourceId deep links");
  assert.ok(code.includes("focusKind"), "routing must parse & build ?object=/?metric= deep links");
  assert.ok(code.includes('if (trimmed === "serving") return "access"'), "Legacy serving route must normalize to access");
});

test("Dead Operations.tsx removed and GovernanceCenter decomposed into focused modules", () => {
  assert.equal(fs.existsSync(path.join(srcDir, "components/Operations.tsx")), false, "Dead Operations.tsx must be deleted");
  const govCode = fs.readFileSync(path.join(srcDir, "components/GovernanceCenter.tsx"), "utf8");
  assert.ok(govCode.split("\n").length < 650, "GovernanceCenter should stay compact (< 650 lines)");
  assert.ok(fs.existsSync(path.join(srcDir, "components/governance/OntologiesSection.tsx")), "OntologiesSection must exist");
  assert.ok(fs.existsSync(path.join(srcDir, "components/governance/MetricsSection.tsx")), "MetricsSection must exist");
  assert.ok(fs.existsSync(path.join(srcDir, "components/governance/RuntimesSettingsSection.tsx")), "RuntimesSettingsSection must exist");
  assert.ok(fs.existsSync(path.join(srcDir, "components/WorkflowGuideDrawer.tsx")), "WorkflowGuideDrawer must exist");
  assert.ok(fs.existsSync(path.join(srcDir, "components/Disclosure.tsx")), "Disclosure component must exist");
});

test("App mounts ErrorBoundary, ToastHost, WorkflowGuideDrawer, and flat drawer-first IA", () => {
  const mainCode = fs.readFileSync(path.join(srcDir, "main.tsx"), "utf8");
  assert.ok(mainCode.includes("<ErrorBoundary>"), "main.tsx must wrap App in ErrorBoundary");

  const appCode = fs.readFileSync(path.join(srcDir, "App.tsx"), "utf8");
  assert.ok(appCode.includes("<ToastHost"), "App must mount ToastHost");
  assert.ok(appCode.includes("<WorkflowGuideDrawer"), "App must mount WorkflowGuideDrawer");
  assert.ok(appCode.includes("<PlatformSettingsView"), "App must mount unified PlatformSettingsView");
  assert.ok(appCode.includes("<MiningDrawer"), "App must mount MiningDrawer");
  assert.ok(appCode.includes("<SlideOverDrawer"), "App must mount SlideOverDrawer overlays");
  assert.ok(!appCode.includes('className="ws-subbar"'), "Global Level-2 ws-subbar must be eliminated");
  assert.ok(appCode.includes("SourceEditModal"), "App must support editing data sources");
  assert.ok(appCode.includes("WorkspaceManageModal"), "App must support workspace manage modal");
  assert.ok(appCode.includes("visible: !!activeNs"), "Ontology Assets (live) must be visible to all roles");

  const settingsCode = fs.readFileSync(path.join(srcDir, "components/PlatformSettingsView.tsx"), "utf8");
  assert.ok(settingsCode.includes("AccessAndServingView"), "PlatformSettingsView must mount AccessAndServingView");
  assert.ok(settingsCode.includes("AlertsCenter"), "PlatformSettingsView must mount AlertsCenter");

  const inspCode = fs.readFileSync(path.join(srcDir, "components/OntologyInspector.tsx"), "utf8");
  assert.ok(inspCode.includes("return null;"), "OntologyInspector must stay closed when nothing is selected");
  assert.ok(inspCode.includes("onClose"), "OntologyInspector must support explicit close");
});
