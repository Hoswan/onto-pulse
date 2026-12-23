import { useState } from "react";
import { Download, Loader2, Plus, Trash2, Upload, X } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { Namespace } from "../types";
import { approve } from "./dialog";

interface Props {
  activeNamespace: Namespace | null;
  mode: "create" | "manage";
  onClose: () => void;
  onCreated: (ns: Namespace) => Promise<void> | void;
  onUpdated: (ns: Namespace) => Promise<void> | void;
  onDeleted: (deletedSlug: string) => Promise<void> | void;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

export function WorkspaceManageModal({
  activeNamespace,
  mode: initialMode,
  onClose,
  onCreated,
  onUpdated,
  onDeleted,
  onNotify,
}: Props) {
  const { lang, tr } = useI18n();
  const [tab, setTab] = useState<"create" | "settings" | "transfer">(
    initialMode === "create" ? "create" : "settings",
  );
  const [newName, setNewName] = useState("");
  const [newSlug, setNewSlug] = useState("");
  const [editName, setEditName] = useState(activeNamespace?.name || "");
  const [editDesc, setEditDesc] = useState(activeNamespace?.description || "");
  const [editLang, setEditLang] = useState(activeNamespace?.language || lang);
  const [overwriteKnowledge, setOverwriteKnowledge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const suggestSlug = (name: string) =>
    name
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const slug = (newSlug.trim() || suggestSlug(newName)).toLowerCase();
    if (!newName.trim() || !slug) {
      setError(tr("请输入名称和英文标识（slug）", "Please enter a name and URL-safe slug."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await api.createNamespace(slug, newName.trim(), lang);
      onNotify(tr(`已创建工作空间「${created.name}」`, `Created workspace "${created.name}"`), "success");
      await onCreated(created);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeNamespace || !editName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateNamespace(activeNamespace.slug, {
        name: editName.trim(),
        description: editDesc.trim(),
        language: editLang,
      });
      onNotify(tr("工作空间信息已更新", "Workspace updated"), "success");
      await onUpdated(updated);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!activeNamespace) return;
    const ok = await approve(
      tr(`永久删除工作空间「${activeNamespace.name}」`, `Delete workspace "${activeNamespace.name}"`),
      tr(
        "此操作将永久删除该空间下的所有数据源、本体版本、指标、评测集、手册与记录，且不可撤销。",
        "This permanently deletes all data sources, ontologies, metrics, eval datasets, playbooks, and logs in this workspace.",
      ),
      tr("确认删除", "Delete Permanently"),
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteNamespace(activeNamespace.slug);
      onNotify(tr(`已删除工作空间「${activeNamespace.name}」`, `Deleted workspace "${activeNamespace.name}"`), "info");
      await onDeleted(activeNamespace.slug);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async () => {
    if (!activeNamespace) return;
    setBusy(true);
    setError(null);
    try {
      const bundle = await api.exportWorkspace(activeNamespace.slug);
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ontopulse-${activeNamespace.slug}-bundle.json`;
      a.click();
      URL.revokeObjectURL(url);
      onNotify(tr("已导出完整工作空间资产包 (.json)", "Exported workspace bundle (.json)"), "success");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleImportFile = async (file: File | null) => {
    if (!activeNamespace || !file) return;
    setBusy(true);
    setError(null);
    try {
      const text = await file.text();
      const bundle = JSON.parse(text) as Record<string, unknown>;
      const res = await api.importWorkspace(activeNamespace.slug, bundle, overwriteKnowledge);
      onNotify(
        tr(
          `导入完成：已导入 ${String(res.views_imported ?? 0)} 个视图、${String(res.knowledge_docs_imported ?? 0)} 篇文档、${String(res.eval_scenarios_imported ?? 0)} 条评测用例${res.changeset_id ? "，并生成待评审变更提案" : ""}`,
          `Imported ${String(res.views_imported ?? 0)} views, ${String(res.knowledge_docs_imported ?? 0)} docs, ${String(res.eval_scenarios_imported ?? 0)} eval scenarios${res.changeset_id ? " + staged changeset" : ""}`,
        ),
        "success",
      );
      await onUpdated(activeNamespace);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 520, width: "92vw" }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2 style={{ margin: 0, fontSize: 16 }}>
            {tab === "create"
              ? tr("新建工作空间", "New Workspace")
              : tr(`管理工作空间 · ${activeNamespace?.name || ""}`, `Manage Workspace · ${activeNamespace?.name || ""}`)}
          </h2>
          <button type="button" className="btn btn-icon btn-ghost" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div style={{ padding: "12px 20px 0" }}>
          <div className="segmented-control" style={{ width: "100%" }}>
            <button
              type="button"
              className={`seg-btn ${tab === "create" ? "active" : ""}`}
              style={{ flex: 1 }}
              onClick={() => setTab("create")}
            >
              <Plus size={13} style={{ marginRight: 4, verticalAlign: "-2px" }} />
              {tr("新建空间", "Create New")}
            </button>
            {activeNamespace && (
              <>
                <button
                  type="button"
                  className={`seg-btn ${tab === "settings" ? "active" : ""}`}
                  style={{ flex: 1 }}
                  onClick={() => setTab("settings")}
                >
                  {tr("编辑 / 删除", "Edit / Delete")}
                </button>
                <button
                  type="button"
                  className={`seg-btn ${tab === "transfer" ? "active" : ""}`}
                  style={{ flex: 1 }}
                  onClick={() => setTab("transfer")}
                >
                  {tr("迁移导入导出", "Export / Import")}
                </button>
              </>
            )}
          </div>
        </div>

        <div style={{ padding: "16px 20px 20px" }}>
          {tab === "create" && (
            <form onSubmit={handleCreate} style={{ display: "grid", gap: 12 }}>
              <div>
                <label className="form-label">{tr("空间名称", "Workspace Name")}</label>
                <input
                  className="input"
                  required
                  autoFocus
                  placeholder={tr("例如：供应链运营中心", "e.g. Supply Chain Ops")}
                  value={newName}
                  onChange={(e) => {
                    setNewName(e.target.value);
                    if (!newSlug) setNewSlug(suggestSlug(e.target.value));
                  }}
                />
              </div>
              <div>
                <label className="form-label">{tr("英文标识 (Slug，用于 URL 和 CLI)", "URL & CLI Slug")}</label>
                <input
                  className="input mono"
                  required
                  pattern="[a-z0-9][a-z0-9-]{0,62}"
                  placeholder="supply-chain-ops"
                  value={newSlug}
                  onChange={(e) => setNewSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
                />
              </div>
              {error && <div style={{ fontSize: 12.5, color: "var(--sem-negative)" }}>{error}</div>}
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button type="button" className="btn" onClick={onClose}>
                  {tr("取消", "Cancel")}
                </button>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  {busy ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
                  {tr("创建空间", "Create Workspace")}
                </button>
              </div>
            </form>
          )}

          {tab === "settings" && activeNamespace && (
            <form onSubmit={handleUpdate} style={{ display: "grid", gap: 12 }}>
              <div>
                <label className="form-label">{tr("空间标识 (Slug)", "Slug")}</label>
                <input className="input mono" disabled value={activeNamespace.slug} />
              </div>
              <div>
                <label className="form-label">{tr("显示名称", "Display Name")}</label>
                <input className="input" required value={editName} onChange={(e) => setEditName(e.target.value)} />
              </div>
              <div>
                <label className="form-label">{tr("空间简介", "Description")}</label>
                <textarea className="textarea" rows={3} value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
              </div>
              <div>
                <label className="form-label">{tr("默认语言", "Default Language")}</label>
                <select className="input" value={editLang} onChange={(e) => setEditLang(e.target.value)}>
                  <option value="zh-CN">简体中文 (zh-CN)</option>
                  <option value="en">English (en)</option>
                </select>
              </div>
              {error && <div style={{ fontSize: 12.5, color: "var(--sem-negative)" }}>{error}</div>}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: 6 }}>
                <button
                  type="button"
                  className="btn"
                  style={{ color: "var(--sem-negative)" }}
                  disabled={busy}
                  onClick={() => void handleDelete()}
                >
                  <Trash2 size={14} /> {tr("删除此空间", "Delete Workspace")}
                </button>
                <div style={{ display: "flex", gap: 8 }}>
                  <button type="button" className="btn" onClick={onClose}>
                    {tr("取消", "Cancel")}
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={busy}>
                    {tr("保存修改", "Save")}
                  </button>
                </div>
              </div>
            </form>
          )}

          {tab === "transfer" && activeNamespace && (
            <div style={{ display: "grid", gap: 16 }}>
              <div className="panel" style={{ padding: 14 }}>
                <div style={{ fontWeight: 600, fontSize: 13.5, marginBottom: 4 }}>
                  {tr("导出整空间资产包（跨环境迁移）", "Export Workspace Bundle (Dev → Staging → Prod)")}
                </div>
                <p style={{ margin: "0 0 10px", fontSize: 12.5, color: "var(--ink-secondary)" }}>
                  {tr(
                    "打包导出已发布本体类、关系、规则、算子、指标、视图、场景手册、概念 Wiki 和评测集（不包含敏感密钥）。",
                    "Exports published classes, relations, rules, operators, metrics, views, playbooks, wikis, and eval scenarios (secrets excluded).",
                  )}
                </p>
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void handleExport()}>
                  <Download size={14} /> {tr("导出 JSON 资产包", "Download JSON Bundle")}
                </button>
              </div>

              <div className="panel" style={{ padding: 14 }}>
                <div style={{ fontWeight: 600, fontSize: 13.5, marginBottom: 4 }}>
                  {tr("导入资产包到当前空间", "Import Bundle Into Current Workspace")}
                </div>
                <p style={{ margin: "0 0 10px", fontSize: 12.5, color: "var(--ink-secondary)" }}>
                  {tr(
                    "导入的本体模型将作为待评审变更集进入治理流程，确保发布门禁与人工复核生效。",
                    "Imported ontology elements enter review as a governed changeset so publish gates and review apply.",
                  )}
                </p>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, marginBottom: 10 }}>
                  <input
                    type="checkbox"
                    checked={overwriteKnowledge}
                    onChange={(e) => setOverwriteKnowledge(e.target.checked)}
                  />
                  {tr("覆盖同名场景手册与概念 Wiki", "Overwrite existing Playbooks & Wikis with same slug")}
                </label>
                <label className="btn" style={{ display: "inline-flex", cursor: "pointer" }}>
                  <Upload size={14} />
                  <span>{busy ? tr("正在导入…", "Importing…") : tr("选择 .json 资产包导入", "Choose .json Bundle")}</span>
                  <input
                    type="file"
                    accept=".json,application/json"
                    style={{ display: "none" }}
                    disabled={busy}
                    onChange={(e) => void handleImportFile(e.target.files?.[0] || null)}
                  />
                </label>
              </div>
              {error && <div style={{ fontSize: 12.5, color: "var(--sem-negative)" }}>{error}</div>}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
