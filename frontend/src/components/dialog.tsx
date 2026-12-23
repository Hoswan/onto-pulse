import { createRoot } from "react-dom/client";
import { useEffect, useRef } from "react";
import { trStatic } from "../i18n";

function Decision({
  message,
  detail,
  confirmLabel,
  initial,
  finish,
}: {
  message: string;
  detail?: string;
  confirmLabel?: string;
  initial?: string;
  finish: (result: string | null) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  const hasDetail = Boolean(detail && detail.trim());
  return (
    <dialog
      ref={ref}
      className="decision-modal"
      aria-labelledby="decision-title"
      onCancel={(e) => {
        e.preventDefault();
        finish(null);
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          finish(String(new FormData(e.currentTarget).get("answer") ?? ""));
        }}
      >
        <h2 id="decision-title">
          {hasDetail
            ? message
            : initial === undefined
            ? trStatic("确认操作", "Confirm Action")
            : trStatic("填写信息", "Enter Details")}
        </h2>
        <label>
          {hasDetail ? detail : message}
          {initial !== undefined && <input name="answer" autoFocus required defaultValue={initial} />}
        </label>
        <footer>
          <button type="button" className="btn" onClick={() => finish(null)}>
            {trStatic("取消", "Cancel")}
          </button>
          <button className="btn btn-primary">{confirmLabel || trStatic("确认", "Confirm")}</button>
        </footer>
      </form>
    </dialog>
  );
}
function openDecision(message: string, initial?: string, detail?: string, confirmLabel?: string) {
  const el = document.createElement("div");
  document.body.append(el);
  const root = createRoot(el);
  return new Promise<string | null>((resolve) =>
    root.render(
      <Decision
        message={message}
        detail={detail}
        confirmLabel={confirmLabel}
        initial={initial}
        finish={(result) => {
          el.querySelector("dialog")?.close();
          root.unmount();
          el.remove();
          resolve(result);
        }}
      />,
    ),
  );
}
export const askText = (message: string, initial = "") => openDecision(message, initial);
export const approve = async (message: string, detail?: string, confirmLabel?: string) =>
  (await openDecision(message, undefined, detail, confirmLabel)) !== null;
