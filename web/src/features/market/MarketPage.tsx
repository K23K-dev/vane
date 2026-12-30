import type { ReactNode } from "react";
import type { MarketSnapshot } from "../../lib/market";
import "./MarketOverview.css";

type Status = {
  loading: boolean;
  error: string;
  saved?: boolean;
  onRefresh: () => void;
};

export type MarketPageProps = Status & { data: MarketSnapshot | null; revision?: number };

export default function MarketPage({title, children, loading, error, saved, onRefresh}:
  Status & {title: string; children: ReactNode}) {
  return <main className="market-shell">
    <header className="market-title-row">
      <h1>{title}</h1>
      {saved && <span className="market-saved" role="status">Saved overview</span>}
    </header>
    {error && <div className="panel view-failure">
      <p role="alert">{error}</p>
      <button type="button" onClick={onRefresh} disabled={loading}>Retry</button>
    </div>}
    {children}
  </main>;
}
