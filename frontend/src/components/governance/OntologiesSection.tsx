import { useState } from "react";
import {
  CheckCircle2,
  Copy,
  Download,
  History,
  Plus,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { availableViewSlug } from "../../utils/businessViews";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import type { OntologyInfo, OntologyViewInfo, W3CExport } from "../../types";
import { approve } from "../dialog";
import { Disclosure } from "../Disclosure";

interface Props {
  namespaceSlug: string;
  admin: boolean;
  ontologies: OntologyInfo[];
  views: OntologyViewInfo[];
  publishedClasses: Array<{ name: string; display_name: string; domain_tag: string }>;
  openView?: (slug:string)=>void;
  onReload: () => Promise<void>;
  onRefreshWorkspace: () => Promise<void>;
  onBanner: (msg: string) => void;
}

export function OntologiesSection({
  namespaceSlug,
  admin,
  ontologies,
  views,
  publishedClasses,
  onReload, openView,
  onRefreshWorkspace,
  onBanner,
}: Props) {
  const { tr } = useI18n();
  const [busy, setBusy] = useState(false);
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [versionsTarget, setVersionsTarget] = useState<OntologyInfo | null>(null);
  const [versionsList, setVersionsList] = useState<Array<{ version: number; title: string }>>([]);

  // Semantic View creation state
  const [vName, setVName] = useState("");
  const [vSlug, setVSlug] = useState("");
  const [vDesc, setVDesc] = useState("");
  const [vSelectedClasses, setVSelectedClasses] = useState<string[]>([]);
  const suggestedSlug = vName.trim() ? availableViewSlug(vName.trim(), new Set(views.map(v => v.slug))) : "";
  const viewSlug = vSlug.trim() || suggestedSlug;
  const slugError = views.some(v => v.slug === viewSlug)
    ? tr("标识已被使用，请更换。", "This ID is already in use.")
    : viewSlug && !/^[a-z0-9][a-z0-9_-]{0,127}$/.test(viewSlug)
      ? tr("请用小写字母或数字开头，可包含 - 和 _，最长 128 位。", "Use lowercase letters, numbers, - or _. Start with a letter or number. Limit 128 characters.")
      : "";

  // BYOO Turtle import state
  const [showByooImport, setShowByooImport] = useState(false);
  const [byooSlug, setByooSlug] = useState("");
  const [byooName, setByooName] = useState("");
  const [byooTurtle, setByooTurtle] = useState("");

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">{tr("本体版本与语义视图", "Ontology Versions & Semantic Views")}</h1>
          <p className="page-subtitle">
            {tr(
              "管理已发布与草稿本体版本、恢复历史版本、W3C OWL 2 / R2RML 导出、语义视图切分与 BYOO Turtle 导入。",
              "Manage ontology versions, atomic rollbacks, W3C OWL 2 / R2RML export, semantic views, and BYOO Turtle imports.",
            )}
          </p>
        </div>
        <span className="tabular" style={{ fontSize: 13, color: "var(--ink-muted)" }}>
          {tr(`共 ${ontologies.length} 套本体`, `${ontologies.length} ontologies`)}
        </span>
      </div>

      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <table className="table-clean">
          <thead>
            <tr>
              <th>Slug</th>
              <th>{tr("名称", "Name")}</th>
              <th>{tr("来源类型", "Kind")}</th>
              <th>{tr("状态", "Status")}</th>
              <th>{tr("版本", "Version")}</th>
              <th style={{ textAlign: "right" }}>{tr("操作", "Actions")}</th>
            </tr>
          </thead>
          <tbody>
            {ontologies.map((o) => (
              <tr key={o.id}>
                <td className="mono">{o.slug}</td>
                <td style={{ fontWeight: 500 }}>{o.name}</td>
                <td>
                  <span className="tag">{o.kind}</span>
                </td>
                <td>
                  <span className={`tag ${o.status === "published" ? "tag-positive" : "tag-warning"}`}>
                    <span className={`status-dot ${o.status === "published" ? "positive" : "warning"}`} />
                    {o.status}
                  </span>
                </td>
                <td className="mono tabular">v{o.version}</td>
                <td style={{ textAlign: "right" }}>
                  <div style={{ display: "inline-flex", gap: 6 }}>
                    {o.status === "published" && o.kind !== "builtin" && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const vers = await api.versions(namespaceSlug, o.slug);
                            setVersionsTarget(o);
                            setVersionsList(vers);
                          } catch (e) {
                            onBanner((e as Error).message);
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <History size={13} strokeWidth={1.5} />
                        {tr("版本与回滚", "Versions")}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          setW3CExport(await api.exportW3C(namespaceSlug, o.slug));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      {tr("导出 Turtle / R2RML", "Export Turtle / R2RML")}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {versionsTarget && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">
                {tr(
                  `历史版本与回滚 · ${versionsTarget.name} (当前 v${versionsTarget.version})`,
                  `Version History & Rollback · ${versionsTarget.name} (Current v${versionsTarget.version})`,
                )}
              </h2>
              <p className="card-desc">
                {tr("选择一个历史版本即可原子恢复为最新线上版本。", "Select a prior snapshot to atomically restore it as the active version.")}
              </p>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setVersionsTarget(null)}>
              {tr("收起", "Close")}
            </button>
          </div>
          {versionsList.length === 0 ? (
            <p style={{ fontSize: 13, color: "var(--ink-muted)", margin: 0 }}>
              {tr("暂无历史快照。", "No version history snapshots yet.")}
            </p>
          ) : (
            <table className="table-clean">
              <thead>
                <tr>
                  <th style={{ width: 90 }}>{tr("版本", "Version")}</th>
                  <th>{tr("变更说明", "Title")}</th>
                  <th style={{ width: 120, textAlign: "right" }}>{tr("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {versionsList.map((v) => (
                  <tr key={v.version}>
                    <td className="mono">v{v.version}</td>
                    <td>{v.title}</td>
                    <td style={{ textAlign: "right" }}>
                      {v.version === versionsTarget.version ? (
                        <span className="tag tag-positive">{tr("当前版本", "Active")}</span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={busy || !admin}
                          onClick={async () => {
                            if (
                              !(await approve(
                                tr(`回滚到 v${v.version}`, `Restore v${v.version}`),
                                tr(
                                  `确认将「${versionsTarget.name}」恢复到 v${v.version}？将生成新版本号并切换线上服务。`,
                                  `Restore "${versionsTarget.name}" to v${v.version}? This creates a new active version.`,
                                ),
                                tr("确认回滚", "Restore"),
                              ))
                            ) {
                              return;
                            }
                            setBusy(true);
                            try {
                              const res = await api.restore(
                                namespaceSlug,
                                versionsTarget.slug,
                                v.version,
                                versionsTarget.version,
                              );
                              onBanner(
                                tr(
                                  `已回滚并发布为 v${res.published_version}`,
                                  `Restored and published as v${res.published_version}`,
                                ),
                              );
                              setVersionsTarget(null);
                              await onRefreshWorkspace();
                            } catch (e) {
                              onBanner((e as Error).message);
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          {tr("回滚此版", "Restore")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {w3cExport && (
        <div className="card">
          <div className="card-header">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 13.5,
                color: w3cExport.validation.valid ? "var(--sem-positive)" : "var(--sem-negative)",
              }}
            >
              <CheckCircle2 size={16} strokeWidth={1.5} />
              <span>
                {tr("W3C 导出结果 · pyoxigraph 严格校验：", "W3C Export · pyoxigraph Validation: ")}
                {w3cExport.validation.valid ? tr("通过", "Passed") : tr("发现问题", "Issues Found")}
              </span>
            </div>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  const blob = new Blob([w3cExport.owl_turtle], { type: "text/turtle;charset=utf-8" });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = `${w3cExport.ontology_slug}.ttl`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download size={14} strokeWidth={1.5} /> {tr("下载 .ttl", "Download .ttl")}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  void navigator.clipboard.writeText(w3cExport.owl_turtle);
                  onBanner(tr("已复制 OWL 2 Turtle 源码到剪贴板。", "OWL 2 Turtle copied to clipboard."));
                }}
              >
                <Copy size={14} strokeWidth={1.5} /> {tr("复制 OWL", "Copy OWL")}
              </button>
            </div>
          </div>
          <pre className="code-block">{w3cExport.owl_turtle}</pre>
          {w3cExport.r2rml_turtle.includes("TriplesMap") && (
            <pre className="code-block" style={{ marginTop: 12 }}>
              {w3cExport.r2rml_turtle}
            </pre>
          )}
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">{tr("自定义视图", "Custom views")}</h2>
            <p className="card-desc">
              {tr(
                "可以把同一对象放进多个视图。未加入视图的对象按本体中的领域自动分组。",
                "An object can appear in multiple views. Unassigned objects are grouped by their ontology domain.",
              )}
            </p>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
            <span className="tabular" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
              {tr(`共 ${views.length} 个自定义视图`, `${views.length} custom views`)}
            </span>
            {publishedClasses.length > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const byDomain = new Map<string, string[]>();
                    for (const c of publishedClasses) {
                      const dom = c.domain_tag?.trim() || "general";
                      const arr = byDomain.get(dom) ?? [];
                      arr.push(c.name);
                      byDomain.set(dom, arr);
                    }
                    let created = 0;
                    const used = new Set(views.map(v => v.slug));
                    for (const [dom, names] of byDomain.entries()) {
                      if (views.some(v => v.name === dom && names.every(name=>v.class_names.includes(name)))) continue;
                      const slug = availableViewSlug(dom, used);
                      await api.createView(namespaceSlug, {
                        slug,
                        name: dom,
                        description: tr(`自动按业务域 ${dom} 聚合的视图`, `Auto-generated view for domain ${dom}`),
                        class_names: names,
                      });
                      created += 1;
                    }
                    await onReload();
                    onBanner(
                      tr(
                        `已按业务域自动生成 ${created} 个语义视图。`,
                        `Auto-generated ${created} semantic view(s) by domain.`,
                      ),
                    );
                  } catch (err) {
                    onBanner((err as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <Sparkles size={13} strokeWidth={1.6} />
                {tr("按业务域生成", "Auto-Generate by Domain")}
              </button>
            )}
          </div>
        </div>

        {views.length > 0 && (
          <table className="table-clean" style={{ marginBottom: 14 }}>
            <thead>
              <tr>
                <th>Slug</th>
                <th>{tr("视图名称", "View Name")}</th>
                <th>{tr("包含对象", "Included Classes")}</th>
                <th style={{ width: 64, textAlign: "right" }}>{tr("操作", "Actions")}</th>
              </tr>
            </thead>
            <tbody>
              {views.map((v) => (
                <tr key={v.id}>
                  <td className="mono">{v.slug}</td>
                  <td style={{ fontWeight: 500 }}>
                    {openView?<button className="task-link" onClick={()=>openView(v.slug)}>{v.name} ↗</button>:v.name}
                    {v.description && (
                      <div style={{ fontSize: 12, fontWeight: 400, color: "var(--ink-muted)" }}>{v.description}</div>
                    )}
                  </td>
                  <td className="mono" style={{ fontSize: 12 }}>
                    {(v.class_names || []).join(", ") || tr("全部", "All")}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      disabled={busy}
                      onClick={async () => {
                        if (
                          !(await approve(
                            tr(`删除语义视图「${v.name}」`, `Delete view "${v.name}"`),
                            tr("仅删除该视图分组，不影响底层已发布本体对象。", "Removes this view grouping without affecting published objects."),
                            tr("确认删除", "Delete"),
                          ))
                        ) {
                          return;
                        }
                        setBusy(true);
                        try {
                          await api.deleteView(namespaceSlug, v.slug);
                          await onReload();
                          onBanner(tr(`已删除视图 ${v.name}`, `Deleted view ${v.name}`));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Trash2 size={13} strokeWidth={1.5} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        <Disclosure title={tr("新建视图", "Create view")}>
          <div style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(130px,1fr))", gap: 8, alignItems: "end" }}>
              <div className="field">
                <label htmlFor="view-name" className="field-label">{tr("视图名称", "View name")}</label>
                <input
                  id="view-name"
                  className="input"
                  placeholder={tr("输入视图名称", "Enter a view name")}
                  value={vName}
                  maxLength={256}
                  onChange={(e) => setVName(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="view-slug" className="field-label">{tr("视图标识（可选）", "View ID (optional)")}</label>
                <input id="view-slug" className="input mono" placeholder={suggestedSlug || tr("自动生成", "Generated automatically")}
                  value={vSlug} aria-invalid={!!slugError} onChange={(e) => setVSlug(e.target.value)} />
                {slugError && <small role="alert">{slugError}</small>}
              </div>
              <div className="field">
                <label className="field-label">{tr("视图描述（选填）", "Description (Optional)")}</label>
                <input
                  className="input"
                  placeholder={tr("适用场景或包含范围说明", "Scope or intended use")}
                  value={vDesc}
                  onChange={(e) => setVDesc(e.target.value)}
                />
              </div>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !admin || !!slugError || !vName.trim()}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api.createView(namespaceSlug, {
                      slug: viewSlug,
                      name: vName.trim(),
                      description: vDesc.trim(),
                      class_names: vSelectedClasses,
                    });
                    setVSlug("");
                    setVName("");
                    setVDesc("");
                    setVSelectedClasses([]);
                    await onReload();
                    onBanner(tr("语义视图已保存。", "Semantic view saved."));
                  } catch (err) {
                    onBanner((err as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <Plus size={14} strokeWidth={1.5} /> {tr("保存视图", "Save View")}
              </button>
            </div>

            {publishedClasses.length > 0 && (
              <div className="field">
                <label className="field-label">
                  {tr(
                    `勾选包含的对象（已选 ${vSelectedClasses.length} / ${publishedClasses.length}，不选则包含全部）`,
                    `Select Included Objects (${vSelectedClasses.length} / ${publishedClasses.length} selected; leave empty for all)`,
                  )}
                </label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {publishedClasses.map((cls) => {
                    const picked = vSelectedClasses.includes(cls.name);
                    return (
                      <button
                        key={cls.name}
                        type="button"
                        className={`domain-hub-chip ${picked ? "is-selected" : ""}`}
                        onClick={() =>
                          setVSelectedClasses((prev) =>
                            prev.includes(cls.name) ? prev.filter((n) => n !== cls.name) : [...prev, cls.name],
                          )
                        }
                      >
                        <span className="mono">{cls.name}</span>
                        {cls.display_name && cls.display_name !== cls.name && (
                          <span style={{ color: "var(--ink-muted)", fontSize: 11 }}>{cls.display_name}</span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </Disclosure>
      </div>

      <div className="card">
        <div className="card-header" style={{ marginBottom: showByooImport ? 12 : 0 }}>
          <div>
            <h2 className="card-title">{tr("导入自有本体 (BYOO OWL / Turtle)", "Import Custom Ontology (BYOO OWL / Turtle)")}</h2>
            <p className="card-desc">
              {tr(
                "直接上传行业标准本体（如 FIBO、Schema.org 或企业既有 .ttl / .owl 文件），无需手动复制粘贴源码。",
                "Upload industry-standard ontologies (FIBO, Schema.org) or existing enterprise .ttl / .owl files.",
              )}
            </p>
          </div>
          <button type="button" className="btn btn-sm" onClick={() => setShowByooImport((v) => !v)}>
            <Upload size={13} strokeWidth={1.6} />
            {showByooImport ? tr("收起导入", "Hide Import") : tr("导入 .ttl / .owl 文件", "Import .ttl / .owl")}
          </button>
        </div>
        {showByooImport && (
          <div style={{ display: "grid", gap: 12 }}>
            <div className="field">
              <label className="field-label">
                {tr("上传 Turtle / OWL 文件（自动填充名称与内容）", "Upload Turtle / OWL File (auto-fills slug & content)")}
              </label>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <label className="btn" style={{ cursor: "pointer" }}>
                  <Upload size={13} strokeWidth={1.6} />
                  {tr("选择 .ttl / .owl 文件", "Choose .ttl / .owl File")}
                  <input
                    type="file"
                    accept=".ttl,.turtle,.owl,.rdf,.n3,.txt"
                    style={{ display: "none" }}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      const stem = file.name.replace(/\.[^.]+$/, "");
                      const cleanSlug = stem.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "") || "byoo-onto";
                      if (!byooSlug.trim()) setByooSlug(cleanSlug);
                      if (!byooName.trim()) setByooName(stem);
                      const reader = new FileReader();
                      reader.onload = () => setByooTurtle(String(reader.result || ""));
                      reader.readAsText(file);
                    }}
                  />
                </label>
                {byooTurtle.trim() && (
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    {tr(`已载入 ${byooTurtle.length} 字符`, `Loaded ${byooTurtle.length} chars`)}
                  </span>
                )}
              </div>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <div className="field">
                <label className="field-label">{tr("本体 Slug", "Ontology Slug")}</label>
                <input className="input mono" placeholder="my-ontology" value={byooSlug} onChange={(e) => setByooSlug(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">{tr("显示名称", "Display Name")}</label>
                <input
                  className="input"
                  placeholder={tr("本体显示名称", "Ontology display name")}
                  value={byooName}
                  onChange={(e) => setByooName(e.target.value)}
                />
              </div>
            </div>
            <Disclosure
              title={tr("预览或粘贴 Turtle 源码（可选）", "Preview or Paste Turtle Source (optional)")}
              defaultOpen={Boolean(byooTurtle.trim())}
            >
              <textarea
                className="textarea mono"
                style={{ minHeight: 180 }}
                rows={8}
                placeholder="@prefix owl: <http://www.w3.org/2002/07/owl#> ."
                value={byooTurtle}
                onChange={(e) => setByooTurtle(e.target.value)}
              />
            </Disclosure>
            <div>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !byooSlug.trim() || !byooTurtle.trim()}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await api.importW3C(namespaceSlug, {
                      slug: byooSlug.trim(),
                      name: byooName.trim() || byooSlug.trim(),
                      turtle_content: byooTurtle,
                      publish_immediately: false,
                    });
                    setByooSlug("");
                    setByooName("");
                    setByooTurtle("");
                    setShowByooImport(false);
                    await onRefreshWorkspace();
                    onBanner(
                      tr(
                        `已提交导入评审，共 ${String(res.classes_imported)} 个类。`,
                        `Import submitted for review (${String(res.classes_imported)} classes).`,
                      ),
                    );
                  } catch (e) {
                    onBanner(tr(`BYOO 导入失败：${String(e)}`, `BYOO import failed: ${String(e)}`));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <Upload size={15} strokeWidth={1.5} /> {tr("导入并提交评审", "Import & Submit for Review")}
              </button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
