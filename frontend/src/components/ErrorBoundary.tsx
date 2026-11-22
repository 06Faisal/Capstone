import { Component, type ErrorInfo, type ReactNode } from "react";

/**
 * Catches a screen that fails while drawing, so one broken screen shows a message with a way out instead of a blank page.
 * `resetKey` (the address) clears the error when the user moves to another screen. Nothing on the phone is lost:
 * the driver's waiting changes live in the outbox, not in the screen.
 */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("A screen failed to draw", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (this.state.failed && prev.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="notice notice--error" role="alert" style={{ margin: 16 }}>
        <div className="stack-sm">
          <b>This screen could not be shown.</b>
          <span>Nothing was lost. Reload the page; if it happens again, tell whoever looks after the app what you were doing.</span>
          <div><button type="button" className="btn btn--secondary btn--small" onClick={() => window.location.reload()}>Reload</button></div>
        </div>
      </div>
    );
  }
}
