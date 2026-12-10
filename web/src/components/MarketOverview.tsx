import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { level, observationDate, signedPct, type Indicator, type MarketSnapshot, type Sector } from "../lib/market";
import { tradingViewChart } from "../lib/tradingView";
import MarketHistory, { Sparkline } from "./MarketHistory";
import MarketCalendar from "./MarketCalendar";
import "./MarketOverview.css";

const metrics = [
  ["spy", "S&P 500", "SPY"], ["qqq", "Nasdaq-100", "QQQ"], ["vxn", "Nasdaq volatility", "VXN"],
  ["treasury10y", "10-year Treasury", "10Y"], ["yield_curve", "Yield curve", "10Y − 2Y"], ["cape", "Shiller P/E", "CAPE"],
] as const;

function changeLabel(series: Indicator) {
  if (series.change == null) return "—";
  const n = series.change;
  if (series.unit === "percent") return (n > 0 ? "+" : "") + Math.round(n * 100) + " bp";
  if (series.unit === "usd") return signedPct(series.change_pct);
  return (n > 0 ? "+" : "") + n.toFixed(2) + (series.id === "cape" ? "×" : " pts");
}

function SectorTable({ sectors }: { sectors: Sector[] }) {
  const [period, setPeriod] = useState<"day_pct" | "month_pct" | "ytd_pct">("day_pct");
  const sorted = [...sectors].sort((a, b) => (b[period] ?? -Infinity) - (a[period] ?? -Infinity));
  const scale = Math.max(0.01, ...sectors.map(s => Math.abs(s[period] ?? 0)));
  return <section className="market-panel market-sectors">
    <div className="market-panel-head"><h2>Sector performance</h2>
      <div className="market-segment" aria-label="Sector return period">{([["day_pct","1D"],["month_pct","1M"],["ytd_pct","YTD"]] as const).map(([id,label]) =>
        <button key={id} type="button" aria-pressed={period === id} onClick={() => setPeriod(id)}>{label}</button>)}</div></div>
    <div className="market-sector-rows">{sorted.map(s => {
      const v = s[period];
      const chart = tradingViewChart(s.ticker);
      return <div key={s.ticker} className="market-sector-row" title={observationDate(s.as_of)}>
        <span>{s.name}</span><small>{chart ? <a href={chart} target="_blank" rel="noreferrer" aria-label={`View ${s.ticker} on TradingView`}>{s.ticker}</a> : s.ticker}</small>
        <i className="market-bar-track" aria-hidden="true"><i className={v != null && v < 0 ? "neg" : "pos"} style={{width: (Math.abs(v ?? 0) / scale * 50) + "%"}} /></i>
        <b className={v ? (v < 0 ? "market-down" : "market-up") : undefined}>{signedPct(v)}</b>
      </div>;
    })}</div>
  </section>;
}

type Props = {
  data: MarketSnapshot | null; loading: boolean; error: string;
  onRefresh: () => void;
};
export default function MarketOverview({ data, loading, error, onRefresh }: Props) {
  const [focus, setFocus] = useState("cape");
  const indicators = new Map(data?.indicators.map(series => [series.id, series]));
  const selected = indicators.get(focus);
  return <main className="market-shell">
    <header className="market-title-row"><h1>Market overview</h1>
      <div className="market-update">
        <button type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh market data"><RefreshCw size={14} aria-hidden="true"/> {loading ? "Updating…" : "Refresh"}</button></div>
    </header>
    {error && <p className="market-issue" role="alert">Market refresh failed. {error}</p>}
    <div className="market-tape" aria-label="Market indicators">{metrics.map(([id, label, symbol]) => {
      const series = indicators.get(id);
      return <button key={id} className="market-metric" type="button" aria-label={"View " + label + " history"} aria-pressed={focus === id}
        onClick={() => setFocus(id)}>
        <span className="market-card-top"><small>{symbol}</small><span>{label}</span></span>
        <strong>{series ? level(series.value, series.unit) : "—"}</strong>
        <span className="market-card-bottom"><span className={series?.unit === "usd" ? (series.change ?? 0) < 0 ? "market-down" : "market-up" : ""}>{series ? changeLabel(series) : "—"}</span>
        {series && <Sparkline points={series.history}/>}</span>
      </button>;
    })}</div>
    <div className="market-columns">
      {selected ? <MarketHistory indicator={selected} key={selected.id}/> : <section className="market-history market-wait" role="status"><h2>Indicator history</h2><p>{loading ? "Loading market history…" : "Market history is unavailable."}</p></section>}
      {data ? <SectorTable sectors={data.sectors}/> : <section className="market-panel market-wait" aria-busy={loading}><h2>Sector performance</h2><p>{loading ? "Loading sector returns…" : "Sector returns are unavailable."}</p></section>}
    </div>
    <MarketCalendar/>
    {!!data?.warnings.length && <details className="market-data-notes"><summary>Data notes ({data.warnings.length})</summary>{data.warnings.map(note => <p key={note}>{note}</p>)}</details>}
  </main>;
}
