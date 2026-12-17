import type { ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import type { MarketSnapshot } from "../../lib/market";
import "./MarketOverview.css";

type Status = {
  loading: boolean;
  error: string;
  saved?: boolean;
  onRefresh: () => void;
};

export type MarketPageProps = Status & { data: MarketSnapshot | null; revision?: number };

export default function MarketPage({title, selector, children, loading, error, saved, onRefresh, retryOnly}:
  Status & {title: string; selector?: ReactNode; children: ReactNode; retryOnly?: boolean}) {
  return <main className="market-shell">
    <header className="market-title-row">
      <h1>{title}</h1>
      {selector}
      {saved && <span className="market-saved" role="status">Saved overview</span>}
      {!retryOnly && <button className="market-refresh" type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh market data">
        <RefreshCw size={15} aria-hidden="true"/><span>{loading ? "Updating…" : "Refresh"}</span>
      </button>}
    </header>
    {error && (retryOnly ? <div className="panel view-failure">
      <p role="alert">{error}</p>
      <button type="button" onClick={onRefresh} disabled={loading}>Retry</button>
    </div> : <p className="market-issue" role="alert">Market refresh failed. {error}</p>)}
    {children}
  </main>;
}
