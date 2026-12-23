import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, error: null };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[onto-pulse] Uncaught UI error:", error, info.componentStack);
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }
    const isEn = typeof navigator !== "undefined" && navigator.language?.startsWith("en");
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 24,
          background: "var(--bg-canvas, #f8f9fb)",
          color: "var(--ink-primary, #171717)",
        }}
      >
        <div
          className="card"
          style={{ maxWidth: 520, width: "100%", padding: 28, display: "grid", gap: 14 }}
        >
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600 }}>
            {isEn ? "Something went wrong on this screen" : "当前页面渲染发生异常"}
          </h2>
          <p style={{ margin: 0, fontSize: 13.5, color: "var(--ink-secondary, #525252)", lineHeight: 1.6 }}>
            {isEn
              ? "Your workspace data is safe. You can recover immediately or return to the home view."
              : "您的工作空间数据未受影响，可以立即尝试恢复或返回首页继续操作。"}
          </p>
          {this.state.error?.message && (
            <pre
              className="code-block"
              style={{ margin: 0, fontSize: 12, whiteSpace: "pre-wrap", wordBreak: "break-word" }}
            >
              {this.state.error.message}
            </pre>
          )}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => this.setState({ hasError: false, error: null })}
            >
              {isEn ? "Try Again" : "重试当前视图"}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                window.history.pushState({}, "", "/");
                window.location.reload();
              }}
            >
              {isEn ? "Reload Home" : "刷新并返回首页"}
            </button>
          </div>
        </div>
      </div>
    );
  }
}
