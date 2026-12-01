import { Component, type ReactNode } from "react";

export default class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) return <main className="error-boundary" role="alert">
      <h1>页面暂时无法显示</h1><p>请重新加载页面后重试。</p>
      <button className="primary" onClick={() => window.location.reload()}>重新加载</button>
      <a href="/workspace">返回工作台</a>
    </main>;
    return this.props.children;
  }
}
