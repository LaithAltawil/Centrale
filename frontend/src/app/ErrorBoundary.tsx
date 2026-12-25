import { Component, type ErrorInfo, type ReactNode } from "react";

export default class ErrorBoundary extends Component<
  { children: ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message || "Unexpected UI error" };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is rendered cleanly in fallback UI without crashing shell.
  }

  render() {
    if (this.state.hasError) {
      return (
        <article role="alert" data-testid="error-boundary">
          <h2>Something went wrong</h2>
          <p>{this.state.message}</p>
          <button
            type="button"
            className="primary"
            onClick={() => this.setState({ hasError: false, message: "" })}
          >
            Try again
          </button>
        </article>
      );
    }
    return this.props.children;
  }
}
