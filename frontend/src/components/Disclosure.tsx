import { useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

interface Props {
  title: ReactNode;
  badge?: ReactNode;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}

export function Disclosure({ title, badge, defaultOpen = false, className = "", children }: Props) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`op-disclosure ${open ? "is-open" : ""} ${className}`}>
      <button
        type="button"
        className="op-disclosure-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="op-disclosure-left">
          <ChevronRight size={15} strokeWidth={1.7} className="op-disclosure-chevron" />
          <span className="op-disclosure-title">{title}</span>
        </span>
        {badge && <span className="op-disclosure-badge">{badge}</span>}
      </button>
      {open && <div className="op-disclosure-body">{children}</div>}
    </div>
  );
}
