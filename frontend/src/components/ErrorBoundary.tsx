import { Component, type ErrorInfo, type ReactNode } from "react";
import { Banner } from "./ui";

/** If one screen fails while drawing, the rest of the app stays usable. Give it a `key` so another screen starts afresh. */
export default class ErrorBoundary extends Component<{ children: ReactNode }, { failed: Error | null }> {
  state: { failed: Error | null } = { failed: null };

  static getDerivedStateFromError(error: Error) {
    return { failed: error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("A screen failed to draw", error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="stack">
        <Banner tone="bad" title="This screen could not be shown">
          Your records are not affected by this. Try again, or open another screen. Details: {this.state.failed.message}
        </Banner>
        <div className="row"><button type="button" onClick={() => this.setState({ failed: null })}>Try again</button></div>
      </div>
    );
  }
}
