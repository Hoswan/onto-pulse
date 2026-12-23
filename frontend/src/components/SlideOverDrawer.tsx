import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";
import { useI18n } from "../i18n";

export type DrawerSize = "sm" | "md" | "lg" | "xl";

interface Props {
  open: boolean;
  title: string;
  subtitle?: string;
  size?: DrawerSize;
  headerActions?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  noPadding?: boolean;
}

const WIDTH_BY_SIZE: Record<DrawerSize, string> = {
  sm: "min(440px, 94vw)",
  md: "min(580px, 94vw)",
  lg: "min(760px, 95vw)",
  xl: "min(960px, 96vw)",
};

export function SlideOverDrawer({
  open,
  title,
  subtitle,
  size = "lg",
  headerActions,
  onClose,
  children,
  noPadding = false,
}: Props) {
  const { tr } = useI18n();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="drawer-panel slideover-panel" style={{ width: WIDTH_BY_SIZE[size] }}>
        <header className="drawer-header">
          <div style={{ minWidth: 0 }}>
            <div className="drawer-title">{title}</div>
            {subtitle && <div className="drawer-subtitle">{subtitle}</div>}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
            {headerActions}
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={onClose}
              title={tr("关闭 (Esc)", "Close (Esc)")}
              aria-label={tr("关闭", "Close")}
            >
              <X size={16} />
            </button>
          </div>
        </header>
        <div className={noPadding ? "slideover-body-flush" : "slideover-body"}>{children}</div>
      </aside>
    </div>
  );
}
