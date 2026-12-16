import type { ReactNode } from "react";
import { CalendarDays, RefreshCw } from "lucide-react";
import { formatDate } from "../../lib/format";
import type { MarketSnapshot } from "../../lib/market";
import "./MarketOverview.css";

type Status = {
  loading: boolean;
  error: string;
  saved?: boolean;
  onRefresh: () => void;
};

export type MarketPageProps = Status & { data: MarketSnapshot | null; revision?: number };

export default function MarketPage({title, selector, marketDate, children, loading, error, saved, onRefresh}:
  Status & {title: string; selector?: ReactNode; marketDate?: string; children: ReactNode}) {
  return <main className="market-shell">
    <header className="market-title-row">
      <h1>{title}</h1>
      {selector}
      {marketDate && <span className="market-close"><CalendarDays size={15} aria-hidden="true"/>Close · {formatDate(marketDate)}</span>}
      {saved && <span className="market-saved" role="status">Saved overview</span>}
      <button className="market-refresh" type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh market data">
        <RefreshCw size={15} aria-hidden="true"/><span>{loading ? "Updating…" : "Refresh"}</span>
      </button>
    </header>
    {error && <p className="market-issue" role="alert">Market refresh failed. {error}</p>}
    {children}
  </main>;
}
