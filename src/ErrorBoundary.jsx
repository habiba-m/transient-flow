import { Component } from "react";

// Shows the error instead of a blank page if a component crashes while rendering.
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("AeroGen crashed:", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div style={{ padding: 32, color: "#ffb3c0", background: "#111820", minHeight: "100vh", fontFamily: "system-ui" }}>
        <h2>Something went wrong in {this.props.name || "the app"}.</h2>
        <pre style={{ whiteSpace: "pre-wrap", color: "#e8edf4" }}>{String(this.state.error?.stack || this.state.error)}</pre>
        <button onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    );
  }
}
