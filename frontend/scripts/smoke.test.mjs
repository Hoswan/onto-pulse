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
  assert.match(code, /<MarkdownText content=\{article\?\.body \?\? detail\.content_markdown\}/);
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

test("App mounts ErrorBoundary, ToastHost, WorkflowGuideDrawer, and standalone mining view", () => {
  const mainCode = fs.readFileSync(path.join(srcDir, "main.tsx"), "utf8");
  assert.ok(mainCode.includes("<ErrorBoundary>"), "main.tsx must wrap App in ErrorBoundary");

  const appCode = fs.readFileSync(path.join(srcDir, "App.tsx"), "utf8");
  assert.ok(appCode.includes("<ToastHost"), "App must mount ToastHost");
  assert.ok(appCode.includes("<WorkflowGuideDrawer"), "App must mount WorkflowGuideDrawer");
  assert.ok(appCode.includes("<PlatformSettingsView"), "App must mount unified PlatformSettingsView");
  assert.ok(appCode.includes("<MiningPage"), "App must mount MiningPage");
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

test("Business views share identities, preserve unassigned types and keep metric scope", async () => {
  const ts = await import("typescript");
  const source = fs.readFileSync(path.join(srcDir, "utils/businessViews.ts"), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  });
  const { businessClusters, inCluster } = await import("data:text/javascript," + encodeURIComponent(compiled.outputText));
  const objects = [
    { name: "Employee", id: "person" },
    { name: "Order", id: "order" },
    { name: "Stock", id: "stock", domain_tag: "Warehouse" },
  ];
  const [people, sales, extra] = businessClusters(objects, [
    { slug: "people", class_names: ["Employee"], metric_names: [] },
    { slug: "sales", class_names: ["Order", "Employee"], metric_names: ["revenue"] },
    { slug: "removed", class_names: ["Missing"] },
  ]);
  assert.ok(people.ids.has("person") && sales.ids.has("person"));
  assert.equal(extra.key, "domain:Warehouse");
  assert.deepEqual([...extra.ids], ["stock"]);
  const metric = { name: "revenue", dependent_class_ids: ["person", "stock"] };
  assert.equal(inCluster(metric, people), false);
  assert.equal(inCluster(metric, sales), true);
  assert.equal(inCluster(metric, extra), true);
  assert.equal(businessClusters(objects, [{ slug: "all", class_names: [] }])[0].ids.size, 3);
  assert.deepEqual(businessClusters([], []), []);
});

test("Views and discovered domains use visible relations, preserve shared objects and ignore metric lineage", async () => {
  const ts = await import("typescript");
  const source = fs.readFileSync(path.join(srcDir, "utils/businessViews.ts"), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  });
  const {businessClusters, layoutViews, businessName, connections, withinView, relationPath, availableViewSlug} =
    await import("data:text/javascript," + encodeURIComponent(compiled.outputText));
  const used = new Set(["sales"]);
  assert.equal(availableViewSlug("Sales",used),"sales-2");
  assert.notEqual(availableViewSlug("市场",used),availableViewSlug("生产",used));
  const objects = ["Invoice","Shipment","Order","Person","Other"].map(name=>({id:name,name}));
  const views = Array.from({length:12},(_,i)=>({
    name:"Group "+i, slug:"v"+i,
    class_names:i===0?["Order","Invoice","Person"]:["Order","Shipment","Person"],
    relation_names:i===0?["billed"]:[],
  }));
  const groups=businessClusters(objects,views);
  const edges=[
    {id:"1",label:"billed",kind:"relation",source:"Invoice",target:"Order"},
    {id:"2",label:"shipped",kind:"relation",source:"Shipment",target:"Order"},
    {id:"3",label:"metric",kind:"measures",source:"Other",target:"Order"},
    {id:"4",label:"sales",kind:"relation",source:"Order",target:"Person"},
  ];
  assert.equal(groups.length,13);
  assert.equal(businessName({display_name:"3D (EU)", name:"Region"}),"3D (EU)");
  const raw=objects.map(o=>({...o,domain_tag:o.name}));
  const domains=businessClusters(raw,[]);
  const layout=layoutViews(domains,edges,3);
  assert.equal(layout.ordered[0].title,"Order");
  assert.equal(layout.degree.get("Order"),3);
  assert.equal(layout.degree.has("Other"),false);
  assert.deepEqual(layout.ordered.map(g=>g.key),
    layoutViews([...domains].reverse(),[...edges].reverse(),3).ordered.map(g=>g.key));
  assert.equal(layout.memberships.get("Order").length,1);
  assert.equal(layoutViews(groups,edges,4).memberships.get("Order").length,12);
  assert.deepEqual(connections(groups[0],groups[1],edges),{shared:["Order","Person"],links:[]});
  assert.equal(withinView(edges[0],groups[0]),true);
  assert.equal(withinView(edges[3],groups[0]),false);
  const steps=relationPath(objects,edges,"Shipment","Invoice");
  assert.deepEqual(steps.map(s=>[s.from,s.to,s.edge.source]),[["Shipment","Order","Shipment"],["Order","Invoice","Invoice"]]);
  assert.equal(relationPath(objects,edges,"Other","Invoice"),null);
  assert.equal(relationPath(objects.filter(o=>o.name!=="Order"),edges,"Shipment","Invoice"),null);
  const cross={id:"5",kind:"relation",source:"Shipment",target:"Invoice"};
  assert.deepEqual(connections(groups[0],groups[1],[...edges,cross]).links,[cross]);
});

test("Knowledge articles preserve distinct abstracts, omit duplicate titles and render SQL", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({
    root: path.dirname(srcDir),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    esbuild: { jsx: "automatic" },
  });
  try {
    const { documentTab } = await server.ssrLoadModule("/src/components/PlaybooksView.tsx");
    const manuals = [{ slug: "manual" }];
    const terms = [{ slug: "first" }, { slug: "target" }];
    assert.equal(documentTab("target", manuals, terms, "playbook"), "wiki");
    assert.equal(documentTab("manual", manuals, terms, "wiki"), "playbook");
    assert.equal(documentTab("", [], terms, null), "wiki");
    assert.equal(documentTab("target", manuals, [], "wiki"), "wiki");
    assert.equal(documentTab("", manuals, terms, "playbook"), "playbook");
    const { MarkdownText, articleText } = await server.ssrLoadModule("/src/components/MarkdownText.tsx");
    const doc = articleText("部件", "查看型号。", "# 部件\r\n\r\n查看型号（`Part`）。\n\n~~~sql\nSELECT 1\n~~~");
    assert.equal(doc.summary, "");
    assert.equal(articleText("部件", "查看型号。", "# 部件\n\n查看型号。再核对版本。").summary, "");
    assert.match(doc.body, /^查看型号（`Part`）/);
    const html = renderToStaticMarkup(createElement(MarkdownText, { content: doc.body }));
    assert.match(html, /<code>SELECT 1<\/code>/);
    assert.doesNotMatch(html, /~~~|md-h1/);
    assert.deepEqual(articleText("标题", "摘要", "# 其他章节\n正文"), {
      body: "# 其他章节\n正文", summary: "摘要",
    });
  } finally {
    await server.close();
  }
});

test("Published and draft maps follow the workspace, including a renamed workspace", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({
    root: path.dirname(srcDir),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    esbuild: { jsx: "automatic" },
  });
  try {
    const { BusinessMap } = await server.ssrLoadModule("/src/components/BusinessMap.tsx");
    const { ProposalMap } = await server.ssrLoadModule("/src/components/ProposalMap.tsx");
    const { isCurrentSample } = await server.ssrLoadModule("/src/samples/adventureWorks.ts");
    const { miningRequest, miningRecords } = await server.ssrLoadModule("/src/utils/mining.ts");
    const view = { slug: "05-quality", name: "观测质量", class_names: ["Telescope"], description: "" };
    const graph = {
      objects: [{ id: "o", name: "Telescope", display_name: "望远镜", drift_status: "healthy", rules: [] }],
      views: [view], edges: [], metrics: [],
    };
    const map = (workspaceName, scope = "") =>
      renderToStaticMarkup(createElement(BusinessMap, { ...graph, workspaceName, scope }));
    const initial = map("星云研究中心");
    assert.match(initial, /<h1>星云研究中心<\/h1>/);
    assert.doesNotMatch(initial, /制造集团|公司全景|逾期应收|追溯零件|lucide-clipboard-check/);
    const detail = map("北辰天文台", view.slug);
    assert.match(detail, /<h1>北辰天文台<\/h1>/);
    assert.match(detail, /class="arch-title"[^>]*aria-pressed="true"[^>]*><strong>观测质量/);
    assert.match(detail, /1 类对象 · 0 条内部关系 · 0 条外部关系/);
    assert.doesNotMatch(detail, /星云研究中心/);
    const draft = renderToStaticMarkup(createElement(ProposalMap, {
      workspaceName: "自定义示例名称", views: [], detail: { items: [] },
    }));
    assert.match(draft, /<h1>自定义示例名称<\/h1>/);
    assert.equal(isCurrentSample({ slug: "adventure-works", summary_json: {} }), false);
    const previous = { summary_json: { sample: "adventure-works", sample_version: 2 } };
    assert.equal(isCurrentSample(previous), false);
    assert.equal(isCurrentSample({ summary_json: { sample: "adventure-works", sample_version: 4 } }), false);
    assert.equal(isCurrentSample({ summary_json: { sample: "adventure-works", sample_version: 5 } }), false);
    assert.equal(isCurrentSample({ summary_json: { sample: "adventure-works", sample_version: 6 } }), false);
    const replay = { summary_json: { sample: "adventure-works", sample_version: 7, mining_mode: "sample_replay" } };
    assert.equal(isCurrentSample(replay), true);
    const task = miningRequest("factory", "operations", ["a", "b"], "查找依据", zh => zh);
    assert.deepEqual(task.context.source_ids, ["a", "b"]);
    assert.match(task.prompt, /mine baseline --ontology-slug operations --source-id a --source-id b/);
    assert.match(task.prompt, /schema discover[\s\S]*mine baseline[\s\S]*--dry-run[\s\S]*proposal submit/);
    const englishTask = miningRequest("factory", "operations", ["a"], "", (_, en) => en);
    for (const request of [task, englishTask]) {
      assert.match(request.prompt, /l2_guidance\.wiki_writing/);
      assert.match(request.prompt, /mine wiki-plan --file baseline.json/);
      assert.match(request.prompt, /mine wiki-plan --file proposal.json --check/);
      assert.match(request.prompt, /l2_guidance\.playbook_writing/);
    }
    assert.doesNotMatch(task.prompt, /AdventureWorks|SIM-0524|OPS-010/);
    const record = { ...replay, origin:"external_agent", id:"c", title:"设备故障核查", status:"published" };
    const history = miningRecords([record], [{ id:"t", status:"completed", result_changeset_id:"c" }]);
    assert.equal(history.length,1);
    assert.equal(history[0].change.title, record.title);
    const { parseRoute } = await server.ssrLoadModule("/src/utils/routing.ts");
    assert.equal(parseRoute("/w/other/trace").view, "live");
    assert.equal(parseRoute("/w/other/receivables").view, "live");
    graph.views.push({ ...view, name:"遥测平台", slug:"telemetry" });
    const peerViews = map("北辰天文台");
    assert.equal((peerViews.match(/class="arch-module"/g) || []).length, 2);
    assert.doesNotMatch(peerViews, /筛选视图|arch-filter|复核逾期应收/);
    const cl=(name,domain_tag,label)=>({entity_kind:"class",domain_tag:"旧领域",payload_json:{name,display_name:label,domain_tag}});
    const classes=[cl("Sensor","观测","传感器"),cl("Server","采集","接收机"),cl("Other","地理","观测站")];
    const link={entity_kind:"relation",id:"r",payload_json:{name:"sends",source_class_name:"Sensor",target_class_name:"Server",resolution_spec_json:{display_name:"发送至"}}};
    const items=[...classes,link,{...cl("Rejected","错误","未通过"),decision_status:"rejected"}];
    const draftGraph=renderToStaticMarkup(createElement(ProposalMap,{workspaceName:"新空间",views:[],detail:{items}}));
    const replayGraph=renderToStaticMarkup(createElement(ProposalMap,{workspaceName:"新空间",views:[],detail:{items,changeset:replay}}));
    assert.equal(replayGraph,draftGraph);
    const liveGraph=renderToStaticMarkup(createElement(BusinessMap,{workspaceName:"新空间",views:[],scope:"",metrics:[],
      objects:classes.map(({payload_json:o})=>({...o,id:o.name,drift_status:"healthy",rules:[]})),
      edges:[{id:"e",kind:"relation",label:"sends",source:"Sensor",target:"Server",display_name:"发送至"}]}));
    const canvas=markup=>markup.match(/<div class="arch-canvas".*?<div class="arch-key"/)?.[0];
    assert.ok(canvas(draftGraph));
    assert.equal(canvas(liveGraph),canvas(draftGraph));
    assert.match(draftGraph,/3 个领域视图 · 3 类对象 · 1 条关系/);
    assert.doesNotMatch(draftGraph,/旧领域|未通过|示例草稿|制造集团/);
    assert.doesNotMatch(draftGraph,/class="arch-wire"|data-hub|视图中连接最多/);
    assert.match(draftGraph,/1 条跨视图关系/);
    assert.match(liveGraph,/选择对象查看直接关系/);
    assert.doesNotMatch(liveGraph,/arch-visibility|全部关系|隐藏关系/);
    assert.doesNotMatch(peerViews, /arch-lane|客户经营|产品运营|企业支撑|核查故障影响/);
    assert.equal((peerViews.match(/data-shared="true"/g)||[]).length,2);
    assert.match(peerViews,/2 个自定义视图 · 1 类对象 · 0 条关系/);
    assert.doesNotMatch(peerViews,/class="arch-wire"/);
    const many = Array.from({length:15},(_,i)=>({
      id: String(i), name: "Type"+i, display_name: "观测设备"+i,
      domain_tag: i<12 ? "观测" : "未归类", drift_status: "healthy", rules: [],
    }));
    const links = [
      {id:"a",kind:"relation",source:"0",target:"1",label:"acquires"},
      {id:"b",kind:"relation",source:"0",target:"1",label:"owns"},
      {id:"c",kind:"relation",source:"0",target:"12",label:"connects"},
      {id:"d",kind:"relation",source:"0",target:"0",label:"related"},
      {id:"e",kind:"measures",source:"1",target:"12",label:"metric"},
    ];
    const custom = {...view,class_names:many.slice(0,12).map(o=>o.name),relation_names:["acquires","owns"]};
    const all = renderToStaticMarkup(createElement(BusinessMap,{workspaceName:"观测站",scope:custom.slug,
      objects:many,edges:links,metrics:[],views:[custom]}));
    assert.equal((all.match(/class="arch-node"/g)||[]).length,15);
    assert.doesNotMatch(all,/class="arch-wire"/);
    assert.match(all,/12 类对象 · 2 条内部关系 · 1 条外部关系/);
    assert.match(all,/观测设备14/);
    assert.doesNotMatch(all,/atlas-explore|NaN|Infinity/);
    const { ontologyLayout }=await server.ssrLoadModule("/src/utils/ontologyLayout.ts");
    const { businessClusters }=await server.ssrLoadModule("/src/utils/businessViews.ts");
    const groups=businessClusters(many,[custom]);
    for(const aspect of [.7,1.25,1.85]){
      const layout=ontologyLayout(groups,many,[...links,{...links[0],target:"hidden"}],aspect);
      assert.equal(layout.wires.length,4);
      assert.equal(new Set(layout.wires.map(w=>w.d)).size,4);
      const nodes=layout.regions.flatMap(r=>r.members);
      assert.equal(nodes.length,15);
      for (const n of nodes) {
        assert.ok(n.x>n.width/2 && n.x+n.width/2<layout.width && n.y>14 && n.y+14<layout.height);
        for(const other of nodes) if(other!==n)
          assert.ok(Math.abs(n.y-other.y)>=27 || Math.abs(n.x-other.x)>=(n.width+other.width)/2);
      }
    }
    const { OntologyCanvas } = await server.ssrLoadModule("/src/components/OntologyCanvas.tsx");
    const { RelatedMetrics } = await server.ssrLoadModule("/src/components/OntologyInspector.tsx");
    const metric = {id:"m",name:"active",display_name:"活跃设备数",unit:"台",live_value:null};
    const metricDetails=value=>renderToStaticMarkup(createElement(RelatedMetrics, {metrics:[{...metric,live_value:value}]}));
    assert.match(metricDetails(null),/活跃设备数.*查看定义/);
    assert.doesNotMatch(metricDetails(null),/台|active/);
    assert.match(metricDetails(0),/0 台/);
    const overview=renderToStaticMarkup(createElement(BusinessMap,{
      workspaceName:"观测站",scope:"",objects:many,edges:links,metrics:[metric],views:[custom]
    }));
    assert.match(overview,/1 项指标/);
    assert.doesNotMatch(overview,/atlas-footer|活跃设备数|data-hub/);
    const renderLinks=(props={})=>renderToStaticMarkup(createElement(OntologyCanvas,{
      groups,objects:many,edges:links,...props,
    }));
    const drawn=props=>(renderLinks(props).match(/class="arch-wire"/g)||[]).length;
    assert.equal(drawn(),0);
    assert.equal(drawn({scope:custom.slug}),0);
    assert.equal(drawn({focus:"14"}),0);
    assert.equal(drawn({focus:"m"}),0);
    // One selected object shows every incoming and outgoing edge, including
    // parallel edges and the self-loop. No background or metric links remain.
    assert.equal(drawn({focus:"1"}),2);
    assert.doesNotMatch(renderLinks({focus:"1"}),/connects|related|data-type="cross"/);
    assert.equal(drawn({focus:"0",scope:custom.slug}),4);
    assert.match(renderLinks({focus:"0"}),/data-type="cross" data-lit="true"/);
    assert.match(renderLinks({focus:"0"}),/4 条直接关系/);
    assert.equal(drawn({focus:"12"}),1);
    assert.equal(drawn({edgeFocus:"c"}),1);
    const highlight={nodes:["0","12"],edges:["c"]};
    assert.equal(drawn({highlight,focus:"1"}),1);
    assert.match(renderLinks({highlight}),/connects/);
    const { ActionReview } = await server.ssrLoadModule("/src/components/ActionDefinitions.tsx");
    const simulation=renderToStaticMarkup(createElement(ActionReview,{sources:[],payload:{binding_kind:"simulation",policy:{ttl_minutes:30}}}));
    assert.match(simulation,/模拟执行，不写入外部系统/);
    const { ResultTable } = await server.ssrLoadModule("/src/components/ResultTable.tsx");
    const table = renderToStaticMarkup(createElement(ResultTable, {
      rows: [{ lot: "B", client_id: "A", minutes_over: 4 }],
    }));
    assert.match(table, />minutes_over</);
    assert.doesNotMatch(table, /批次|客户编号|超温/);
  } finally {
    await server.close();
  }
});
