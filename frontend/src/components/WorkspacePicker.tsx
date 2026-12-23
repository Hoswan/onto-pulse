import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Plus, Search, Settings2 } from "lucide-react";
import { useI18n } from "../i18n";
import type { Namespace } from "../types";

interface Props {
  namespaces: Namespace[];
  activeSlug: string;
  canCreate: boolean;
  disabled?: boolean;
  onSelect: (slug: string) => void;
  onCreate: () => void;
  onManage?: () => void;
}

export function WorkspacePicker({
  namespaces,
  activeSlug,
  canCreate,
  disabled = false,
  onSelect,
  onCreate,
  onManage,
}: Props) {
  const { tr } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const active = useMemo(
    () => namespaces.find((n) => n.slug === activeSlug) || null,
    [namespaces, activeSlug],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? namespaces.filter(
          (n) =>
            n.name.toLowerCase().includes(q) ||
            n.slug.toLowerCase().includes(q) ||
            (n.description || "").toLowerCase().includes(q),
        )
      : namespaces;
    return list.slice(0, 80);
  }, [namespaces, query]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    const t = window.setTimeout(() => inputRef.current?.focus(), 20);
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(t);
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="ws-picker-wrap" ref={rootRef}>
      <button
        type="button"
        className="ws-picker-trigger"
        disabled={disabled}
        aria-expanded={open}
        aria-label={tr("切换工作空间", "Switch workspace")}
        title={active ? `${active.name} (${active.slug})` : undefined}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="ws-picker-avatar" aria-hidden="true">
          {(active?.name || activeSlug || "W").slice(0, 1).toUpperCase()}
        </span>
        <span className="ws-picker-text">
          <span className="ws-picker-name">{active?.name || activeSlug || tr("选择空间", "Select workspace")}</span>
          {active && <span className="ws-picker-slug mono">{active.slug}</span>}
        </span>
        <ChevronDown size={14} strokeWidth={1.6} className="ws-picker-chevron" aria-hidden="true" />
      </button>

      {open && (
        <div className="ws-popover" role="listbox" aria-label={tr("工作空间列表", "Workspaces")}>
          <div className="ws-popover-search">
            <Search size={14} strokeWidth={1.6} />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={tr(`搜索 ${namespaces.length} 个工作空间`, `Search ${namespaces.length} workspaces`)}
            />
          </div>
          <div className="ws-popover-list">
            {filtered.length === 0 ? (
              <div className="ws-popover-empty">{tr("未找到匹配的工作空间", "No matching workspaces")}</div>
            ) : (
              filtered.map((ns) => {
                const isSelected = ns.slug === activeSlug;
                return (
                  <button
                    key={ns.id}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    className={`ws-popover-item ${isSelected ? "is-selected" : ""}`}
                    onClick={() => {
                      setOpen(false);
                      if (ns.slug !== activeSlug) onSelect(ns.slug);
                    }}
                  >
                    <span className="ws-popover-item-main">
                      <span className="ws-popover-item-name">{ns.name}</span>
                      <span className="ws-popover-item-slug mono">{ns.slug}</span>
                    </span>
                    {isSelected && <Check size={14} strokeWidth={1.8} className="ws-popover-check" />}
                  </button>
                );
              })
            )}
          </div>
          {canCreate && (
            <div className="ws-popover-footer" style={{ display: "grid", gap: 4 }}>
              <button
                type="button"
                className="ws-popover-create"
                onClick={() => {
                  setOpen(false);
                  onCreate();
                }}
              >
                <Plus size={14} strokeWidth={1.6} />
                <span>{tr("新建工作空间", "New workspace")}</span>
              </button>
              {onManage && active && (
                <button
                  type="button"
                  className="ws-popover-create"
                  onClick={() => {
                    setOpen(false);
                    onManage();
                  }}
                >
                  <Settings2 size={14} strokeWidth={1.6} />
                  <span>{tr("管理当前空间 / 导入导出", "Manage / Export & Import")}</span>
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
