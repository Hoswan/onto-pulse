import { createRoot } from "react-dom/client";
import { useEffect, useRef } from "react";

function Decision({
  message,
  initial,
  finish,
}: {
  message: string;
  initial?: string;
  finish: (result: string | null) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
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
        <h2 id="decision-title">{initial === undefined ? "确认操作" : "填写信息"}</h2>
        <label>
          {message}
          {initial !== undefined && <input name="answer" autoFocus required defaultValue={initial} />}
        </label>
        <footer>
          <button type="button" className="btn" onClick={() => finish(null)}>
            取消
          </button>
          <button className="btn btn-primary">确认</button>
        </footer>
      </form>
    </dialog>
  );
}
function openDecision(message: string, initial?: string) {
  const el = document.createElement("div");
  document.body.append(el);
  const root = createRoot(el);
  return new Promise<string | null>((resolve) =>
    root.render(
      <Decision
        message={message}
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
export const approve = async (message: string) => (await openDecision(message)) !== null;
