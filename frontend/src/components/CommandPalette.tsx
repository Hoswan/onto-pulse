import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Boxes,
  Compass,
  Database,
  FolderGit2,
  GitPullRequest,
  Inbox,
  KeyRound,
  ListChecks,
  Network,
  Search,
  Settings,
  Terminal,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { Namespace } from "../types";

export interface PaletteTarget {
  kind: "view" | "workspace" | "object" | "metric" | "operator" | "playbook";
  id: string;
  label: string;
  sublabel?: string;
  meta?: string;
}

interface Props {
  open: boolean;
  onClose: () => void;
  namespaceSlug: string;
  namespaces: Namespace[];
  role?: string;
  onNavigateView: (view: string) => void;
  onSelectWorkspace: (slug: string) => void;
  onJumpToOntologyItem: (kind: "object" | "metric" | "operator", name: string) => void;
  onJumpToPlaybook: (slug: string) => void;
}

interface CatalogSnapshot {
  objects: Array<{ name: string; display_name?: string; domain?: string }>;
  metrics: Array<{ name: string; display_name?: string }>;
  operators: Array<{ name: string; ref?: string; bound_class?: string }>;
  playbooks: Array<{ slug: string; title: string; summary?: string }>;
}

export function CommandPalette({
  open,
  onClose,
  namespaceSlug,
  namespaces,
  role = "admin",
  onNavigateView,
  onSelectWorkspace,
  onJumpToOntologyItem,
  onJumpToPlaybook,
}: Props) {
  const { tr } = useI18n();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const [catalog, setCatalog] = useState<CatalogSnapshot>({
    objects: [],
    metrics: [],
    operators: [],
    playbooks: [],
  });
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActiveIdx(0);
    window.setTimeout(() => inputRef.current?.focus(), 20);
    if (!namespaceSlug) return;
    let alive = true;
    setLoading(true);
    void Promise.all([
      (role==="admin"?api.getLivingGraph:api.getGraphOverview)(namespaceSlug).catch(() => null),
      api.listPlaybooks(namespaceSlug).catch(() => ({ playbooks: [], count: 0 })),
    ]).then(([graph, pbResp]) => {
      if (!alive) return;
      const objects = (graph?.classes || []).map((c) => ({
        name: c.name,
        display_name: c.display_name,
        domain: c.domain_tag,
      }));
      const metrics = (graph?.metrics || []).map((m) => ({
        name: m.name,
        display_name: m.display_name,
      }));
      const operators: Array<{ name: string; ref?: string; bound_class?: string }> = [];
      for (const c of graph?.classes || []) {
        for (const op of c.operators || []) {
          operators.push({
            name: op.name,
            ref: `${c.name}.${op.name}`,
            bound_class: c.name,
          });
        }
      }
      const playbooks = (pbResp?.playbooks || []).map((p) => ({
        slug: p.slug,
        title: p.title,
        summary: p.summary,
      }));
      setCatalog({ objects, metrics, operators, playbooks });
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [open, namespaceSlug,role]);

  const items = useMemo<PaletteTarget[]>(() => {
    const q = query.trim().toLowerCase();
    const out: PaletteTarget[] = [];
    const isAdmin = role === "admin";
    const isBuilder = isAdmin || role === "data_engineer";
    const isReviewer = isBuilder || role === "steward";

    const views: PaletteTarget[] = [
      { kind: "view", id: "desk", label: tr("问答", "Query Desk"), meta: tr("页面", "View") },
      { kind: "view", id: "inbox", label: tr("我的待办", "My Inbox"), meta: tr("页面", "View") },
      { kind: "view", id: "live", label: tr("本体图谱", "Ontology Assets · Explorer"), meta: tr("页面", "View") },
      {
        kind: "view",
        id: "metrics",
        label: tr("本体图谱 · 指标", "Ontology Assets · Metrics"),
        meta: tr("页面", "View"),
      },
      {
        kind: "view",
        id: "playbooks",
        label: tr("本体 · 知识库", "Ontology · Knowledge"),
        meta: tr("页面", "View"),
      },
      ...(isAdmin
        ? [
            {
              kind: "view" as const,
              id: "ontologies",
              label: tr("本体图谱 · 版本与视图", "Ontology Assets · Versions & Views"),
              meta: tr("页面", "View"),
            },
          ]
        : []),
      ...(isBuilder
        ? [
            {
              kind: "view" as const,
              id: "sources",
              label: tr("构建与治理 · 数据源", "Build & Review · Data Sources"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "mine",
              label: tr("构建与治理 · 本体挖掘", "Build & Review · Mining"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "playground",
              label: tr("问答 · 联邦 SQL 调试", "Query Desk · Federated SQL"),
              meta: tr("页面", "View"),
            },
          ]
        : []),
      ...(isReviewer
        ? [
            ...(isAdmin || role === "steward"
              ? [
                  {
                    kind: "view" as const,
                    id: "review",
                    label: tr("构建与治理 · 变更评审", "Build & Review · Review Workbench"),
                    meta: tr("页面", "View"),
                  },
                ]
              : []),
            {
              kind: "view" as const,
              id: "scenarios",
              label: tr("本体评测 · 用例库", "Quality & Actions · Eval Datasets"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "eval",
              label: tr("本体评测 · 评测结果", "Quality & Actions · Eval Results"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "actions",
              label: tr("我的待办 · 动作配置", "Quality & Actions · Business Actions"),
              meta: tr("页面", "View"),
            },
          ]
        : []),
      ...(isAdmin
        ? [
            {
              kind: "view" as const,
              id: "access",
              label: tr("平台设置 · 访问凭证与接入", "Platform Settings · Access & Serving"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "settings",
              label: tr("平台设置 · 助手与运行端", "Platform Settings · LLM & Runtimes"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "alerts",
              label: tr("平台设置 · 告警通知", "Platform Settings · Alerts"),
              meta: tr("页面", "View"),
            },
            {
              kind: "view" as const,
              id: "audit",
              label: tr("平台设置 · 审计日志", "Platform Settings · Audit Log"),
              meta: tr("页面", "View"),
            },
          ]
        : []),
    ];

    const match = (label: string, sub?: string) =>
      !q || label.toLowerCase().includes(q) || (sub || "").toLowerCase().includes(q);

    for (const o of catalog.objects) {
      if (match(o.name, `${o.display_name || ""} ${o.domain || ""}`)) {
        out.push({
          kind: "object",
          id: o.name,
          label: o.name,
          sublabel: o.display_name && o.display_name !== o.name ? o.display_name : o.domain,
          meta: tr("业务对象", "Object"),
        });
      }
    }
    for (const m of catalog.metrics) {
      if (match(m.name, m.display_name)) {
        out.push({
          kind: "metric",
          id: m.name,
          label: m.name,
          sublabel: m.display_name && m.display_name !== m.name ? m.display_name : undefined,
          meta: tr("治理指标", "Metric"),
        });
      }
    }
    for (const op of catalog.operators) {
      const ref = op.ref || op.name;
      if (match(ref, op.bound_class)) {
        out.push({
          kind: "operator",
          id: op.bound_class || ref,
          label: ref,
          sublabel: op.bound_class,
          meta: tr("查询算子", "Operator"),
        });
      }
    }
    for (const pb of catalog.playbooks) {
      if (match(pb.title, `${pb.slug} ${pb.summary || ""}`)) {
        out.push({
          kind: "playbook",
          id: pb.slug,
          label: pb.title,
          sublabel: pb.slug,
          meta: "Playbook",
        });
      }
    }
    for (const v of views) {
      if (match(v.label, v.id)) out.push(v);
    }
    if (q.length > 0) {
      for (const ns of namespaces) {
        if (ns.slug !== namespaceSlug && match(ns.name, ns.slug)) {
          out.push({
            kind: "workspace",
            id: ns.slug,
            label: ns.name,
            sublabel: ns.slug,
            meta: tr("切换空间", "Workspace"),
          });
        }
      }
    }

    return out.slice(0, 32);
  }, [query, catalog, namespaces, namespaceSlug, tr]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  if (!open) return null;

  const pick = (item: PaletteTarget) => {
    onClose();
    if (item.kind === "view") {
      onNavigateView(item.id);
    } else if (item.kind === "workspace") {
      onSelectWorkspace(item.id);
    } else if (item.kind === "playbook") {
      onJumpToPlaybook(item.id);
    } else {
      onJumpToOntologyItem(item.kind, item.id);
    }
  };

  const renderIcon = (item: PaletteTarget) => {
    if (item.kind === "object") return <Boxes size={15} strokeWidth={1.6} />;
    if (item.kind === "metric") return <BarChart3 size={15} strokeWidth={1.6} />;
    if (item.kind === "operator") return <Terminal size={15} strokeWidth={1.6} />;
    if (item.kind === "playbook") return <BookOpen size={15} strokeWidth={1.6} />;
    if (item.kind === "workspace") return <FolderGit2 size={15} strokeWidth={1.6} />;
    const map: Record<string, typeof Activity> = {
      desk: Activity,
      live: Network,
      mine: GitPullRequest,
      review: ListChecks,
      playbooks: BookOpen,
      sources: Database,
      inbox: Inbox,
      serving: KeyRound,
      settings: Settings,
    };
    const Icon = map[item.id] || Compass;
    return <Icon size={15} strokeWidth={1.6} />;
  };

  return (
    <div
      className="cmdk-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={tr("快速跳转", "Quick Jump")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="cmdk-modal">
        <div className="cmdk-input-row">
          <Search size={16} strokeWidth={1.6} />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tr(
              "搜索对象、指标、算子、Playbook、页面或工作空间…",
              "Jump to object, metric, operator, playbook, view, or workspace…",
            )}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((idx) => (items.length ? (idx + 1) % items.length : 0));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((idx) => (items.length ? (idx - 1 + items.length) % items.length : 0));
              } else if (e.key === "Enter" && items[activeIdx]) {
                e.preventDefault();
                pick(items[activeIdx]);
              }
            }}
          />
          <kbd className="keycap">ESC</kbd>
        </div>

        <div className="cmdk-list">
          {loading && items.length === 0 ? (
            <div className="cmdk-empty">{tr("正在索引当前空间资产…", "Indexing workspace assets…")}</div>
          ) : items.length === 0 ? (
            <div className="cmdk-empty">{tr("未找到匹配项", "No matching results")}</div>
          ) : (
            items.map((it, idx) => (
              <button
                key={`${it.kind}-${it.id}-${idx}`}
                type="button"
                className={`cmdk-item ${idx === activeIdx ? "is-active" : ""}`}
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={() => pick(it)}
              >
                <span className="cmdk-item-icon">{renderIcon(it)}</span>
                <span className="cmdk-item-body">
                  <span className="cmdk-item-label">{it.label}</span>
                  {it.sublabel && <span className="cmdk-item-sub">{it.sublabel}</span>}
                </span>
                {it.meta && <span className="cmdk-item-meta">{it.meta}</span>}
              </button>
            ))
          )}
        </div>

        <div className="cmdk-footer">
          <span>
            <kbd className="keycap">↑</kbd> <kbd className="keycap">↓</kbd> {tr("选择", "Navigate")}
          </span>
          <span>
            <kbd className="keycap">↵</kbd> {tr("打开", "Open")}
          </span>
          <span>
            <kbd className="keycap">⌘K</kbd> {tr("全局速跳", "Quick Jump")}
          </span>
        </div>
      </div>
    </div>
  );
}
