import { Component, lazy, Suspense, type ComponentType, type ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import { LoadingRows } from "./Loading";

// React caches failed lazy imports. Remounting the same view can only retry render errors.
class ViewLoadError extends Error {}

export function lazyView<P extends object>(load: () => Promise<{default: ComponentType<P>}>) {
  return lazy(async () => {
    try { return await load(); }
    catch (cause) { throw new ViewLoadError("Could not load view", {cause}); }
  });
}

type Props = { label: string; children: ReactNode };
type State = { failure: "load" | "render" | null };

export default class ViewBoundary extends Component<Props, State> {
  state: State = { failure: null };

  static getDerivedStateFromError(error: unknown): State {
    return { failure: error instanceof ViewLoadError ? "load" : "render" };
  }

  render() {
    const {label, children} = this.props;
    if (!this.state.failure) {
      return <Suspense fallback={<main className="view-loading">
        <header aria-hidden="true"><span className="skeleton"/></header>
        <div className="panel"><LoadingRows label={`Loading ${label.toLowerCase()}…`} rows={6}/></div>
      </main>}>
        {children}
      </Suspense>;
    }
    const reload = this.state.failure === "load";
    return <main>
      <header><h1>{label}</h1></header>
      <section className="panel view-failure">
        <p role="alert">{reload
          ? "This tab couldn’t load. Reload Vane or switch to another tab."
          : "This tab ran into a problem. Try again or switch to another tab."}</p>
        <button type="button" onClick={() => reload ? window.location.reload() : this.setState({failure: null})}>
          <RefreshCw size={15} aria-hidden="true"/>{reload ? "Reload Vane" : "Try again"}
        </button>
      </section>
    </main>;
  }
}
