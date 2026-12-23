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

test("PlaybooksView renders MarkdownText instead of raw pre block", () => {
  const code = fs.readFileSync(path.join(srcDir, "components/PlaybooksView.tsx"), "utf8");
  assert.ok(code.includes("<MarkdownText content={detail.content_markdown}"), "PlaybooksView must render MarkdownText");
  assert.ok(code.includes("deleteKnowledgeDoc"), "PlaybooksView must support document deletion");
});

test("URL routing helper parses /w/:slug/:view and normalizes legacy serving route", () => {
  const code = fs.readFileSync(path.join(srcDir, "utils/routing.ts"), "utf8");
  assert.ok(code.includes("export function parseRoute"), "parseRoute must exist");
  assert.ok(code.includes("export function buildRoute"), "buildRoute must exist");
  assert.ok(code.includes('if (trimmed === "serving") return "access"'), "Legacy serving route must normalize to access");
});

test("App wraps ErrorBoundary in main.tsx and uses ToastHost + 6-workspace IA", () => {
  const mainCode = fs.readFileSync(path.join(srcDir, "main.tsx"), "utf8");
  assert.ok(mainCode.includes("<ErrorBoundary>"), "main.tsx must wrap App in ErrorBoundary");

  const appCode = fs.readFileSync(path.join(srcDir, "App.tsx"), "utf8");
  assert.ok(appCode.includes("<ToastHost"), "App must mount ToastHost");
  assert.ok(appCode.includes("SourceEditModal"), "App must support editing data sources");
  assert.ok(appCode.includes("WorkspaceManageModal"), "App must support workspace manage modal");
  assert.ok(appCode.includes("AlertsCenter"), "App must mount AlertsCenter");
  assert.ok(appCode.includes("AccessAndServingView"), "App must mount unified AccessAndServingView");
  assert.ok(appCode.includes("visible: !!activeNs"), "Ontology Assets (live) must be visible to all roles");
});
