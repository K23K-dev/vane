import { useEffect, useMemo, useState } from "react";
import { LoadingChart } from "../components/Loading";
import { useHistory } from "../lib/useHistory";
import { drawdownSeries } from "./drawdown";
import { ctaSeries } from "./cta";
import type { Indicator } from "../lib/market";
import { withSession, type Intraday } from "../features/market/useIntraday";
import MarketHistory from "./MarketHistory";

// An incomplete Bitcoin archive can still plot prices but cannot establish an all-time high.
const validBitcoinDrawdown = (series: Indicator) => !!drawdownSeries(series);

export function LoadingHistory({ focus, label = "Loading history…" }: { focus: string; label?: string }) {
  return <section className="market-panel market-history loading-history" data-indicator={focus}>
    <LoadingChart label={label}/>
  </section>;
}

export default function FullHistory({ id, snapshot, focus, revision, crypto, preview, comparison, intraday,
  quotePending, historyStart }: {
  id: string; snapshot?: string; focus: string; revision?: number; crypto?: Indicator;
  preview?: Indicator; comparison?: Indicator; intraday?: Intraday;
  quotePending?: boolean; historyStart?: string;
}) {
  // The ETF session chart is self-contained. Drawdowns and volatility percentiles need daily data.
  const etf = id === focus && (id === "spy" || id === "qqq");
  const [requests, setRequests] = useState(0);
  const deferred = etf && !requests;
  useEffect(() => {
    if (!deferred || !snapshot || intraday) return;
    if (!quotePending) {
      setRequests(1);
      return;
    }
    // Fall back even if the stream hangs before its first usable price.
    const timer = window.setTimeout(() => setRequests(1), 1200);
    return () => window.clearTimeout(timer);
  }, [deferred, snapshot, intraday, quotePending]);
  const accept = useMemo(() => {
    if (focus === "btc_drawdown") return validBitcoinDrawdown;
    // A hosted publication can gain the full Cboe archive without changing its timestamp.
    if (id === "put_call" && historyStart) return (series: Indicator) => series.history[0].date <= historyStart;
  }, [focus, id, historyStart]);
  const { entry, failed } = useHistory(deferred ? undefined : id, snapshot, (revision ?? 0) + requests, preview,
    undefined, accept);
  // Reuse the opening chart. A missing comparison must not hide FINRA's own data.
  const spy = useHistory(id === "margin_debt" ? "spy" : undefined, snapshot, revision, comparison);
  // A newer summary can arrive before its history. Keep the current session
  // visible while the previous history is still mounted.
  const session = intraday && entry?.series.as_of && entry.series.as_of > intraday.day ? undefined : intraday;
  const indicator = useMemo(() => {
    let series = entry?.series;
    if (session && series) series = withSession(series, session);
    if (crypto && series && entry?.snapshot === snapshot) {
      // The preview includes today's evolving candle. Reuse the completed days
      // instead of downloading a decade of prices every time the quote changes.
      const last = crypto.history.at(-1);
      if (last && series.history.at(-1)?.date === last.date) {
        series = { ...crypto, history: [...series.history.slice(0, -1), last] };
      }
    }
    if (focus === "cta") return ctaSeries(series);
    return focus === id ? series : drawdownSeries(series);
  }, [entry, focus, id, crypto, snapshot, session]);
  // Keep the 1D cursor and any requested range while a longer history downloads.
  if (!entry && id === focus && intraday && preview) {
    return <MarketHistory key={focus} indicator={preview} intraday={intraday} intradayOnly
      historyStart={historyStart}
      requestDaily={etf && snapshot ? () => { if (deferred || failed) setRequests(n => n + 1); } : undefined}
      notice={failed ? "Daily history unavailable. Showing the latest session." : undefined}/>;
  }
  const missing = !indicator && entry?.snapshot === snapshot;
  if (!indicator && !failed && !missing) return <LoadingHistory focus={focus}/>;
  if (!indicator) return <section className="market-panel market-history" role="status">
    <div className="market-wait">
      <h2>Indicator history</h2>
      <p>History unavailable.</p>
      {failed && <button type="button" className="market-retry" onClick={() => setRequests(n => n + 1)}>Retry</button>}
    </div>
  </section>;
  const notice = failed ? "Refresh failed. Showing the previous chart."
    : entry?.snapshot !== snapshot ? "Updating chart…" : undefined;
  return <MarketHistory key={focus} indicator={indicator} notice={notice} intraday={session}
    spy={spy.entry?.snapshot === entry?.snapshot ? spy.entry?.series : undefined}/>;
}
