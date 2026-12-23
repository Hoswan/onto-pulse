import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

export interface ToastItem {
  id: number;
  message: string;
  tone: "info" | "success" | "error";
}

interface Props {
  toasts: ToastItem[];
  onDismiss: (id: number) => void;
}

export function ToastHost({ toasts, onDismiss }: Props) {
  if (!toasts.length) return null;
  return (
    <div className="toast-host" role="region" aria-live="polite" aria-label="Notifications">
      {toasts.map((t) => (
        <div key={t.id} className={`toast-item is-${t.tone}`}>
          <span className="toast-icon">
            {t.tone === "error" ? (
              <AlertCircle size={15} strokeWidth={1.8} />
            ) : t.tone === "success" ? (
              <CheckCircle2 size={15} strokeWidth={1.8} />
            ) : (
              <Info size={15} strokeWidth={1.8} />
            )}
          </span>
          <span className="toast-msg">{t.message}</span>
          <button
            type="button"
            className="toast-close"
            onClick={() => onDismiss(t.id)}
            aria-label="Dismiss"
          >
            <X size={13} strokeWidth={1.7} />
          </button>
        </div>
      ))}
    </div>
  );
}
