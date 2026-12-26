import { tr } from "../lib/tr";
import React from "react";

type Props = {
  children: React.ReactNode;
  /** When this value changes (e.g. the route path) a previous error is cleared. */
  resetKey?: string;
  /** "page" keeps the surrounding app chrome visible; "app" is the last-resort full screen. */
  level?: "page" | "app";
};
type State = { error: Error | null };

const RELOAD_FLAG = "agro_chunk_reload";

function isChunkLoadError(error: Error): boolean {
  const msg = `${error?.name || ""} ${error?.message || ""}`;
  return /ChunkLoadError|Loading chunk|Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed/i.test(msg);
}

/**
 * Stops one broken screen from turning the whole app white. Shows a recovery screen with
 * Retry / Home instead. A stale or failed lazy-loaded page (common after an update or on a
 * weak network) is retried once automatically with a full reload.
 */
export default class ErrorBoundary extends React.Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error) {
    // eslint-disable-next-line no-console
    console.error("Screen crashed:", error);
    if (isChunkLoadError(error)) {
      try {
        if (sessionStorage.getItem(RELOAD_FLAG) !== "1") {
          sessionStorage.setItem(RELOAD_FLAG, "1");
          window.location.reload();
        }
      } catch {
        // storage blocked: fall through to the manual Retry button
      }
    }
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
    if (!this.state.error) {
      try { sessionStorage.removeItem(RELOAD_FLAG); } catch { /* ignore */ }
    }
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const full = this.props.level === "app";
    return (
      <div
        role="alert"
        className={`flex flex-col items-center justify-center gap-3 bg-cream p-6 text-center text-forest ${full ? "min-h-screen" : "min-h-[60vh]"}`}
      >
        <div className="text-4xl" aria-hidden="true">🌾</div>
        <h2 className="text-lg font-bold">{tr("Something went wrong on this screen")}</h2>
        <p className="max-w-xs text-sm text-ink-soft">
          {tr("Your data is safe. Please try again, or go back to Home.")}
        </p>
        <div className="flex gap-2">
          <button
            onClick={() => (isChunkLoadError(error) ? window.location.reload() : this.setState({ error: null }))}
            className="min-h-11 rounded-full bg-forest px-5 text-sm font-bold text-white"
          >
            {tr("Try again")}
          </button>
          <button
            onClick={() => { window.location.href = "/"; }}
            className="min-h-11 rounded-full border border-line px-5 text-sm font-semibold"
          >
            {tr("Go to Home")}
          </button>
        </div>
      </div>
    );
  }
}
