import { useEffect, useMemo, useState } from "react";
import {
  Boxes, Cpu, Factory, Fuel, HeartPulse, House, Landmark, RadioTower, RefreshCw, ShoppingBag,
  ShoppingBasket, Zap, type LucideIcon,
} from "lucide-react";
import { changeLabel, level, signedPct, type Indicator, type MarketSnapshot, type Sector } from "../lib/market";
import { fetchJson } from "../lib/api";
import { rememberCape, savedCape } from "../lib/marketPreview";
import { useTabCache } from "../lib/tabCache";
import { tradingViewChart } from "../lib/tradingView";
import { todayEastern } from "../lib/format";
import { drawdownSeries } from "../lib/drawdown";
import MarketHighlights from "./MarketHighlights";
import MarketHistory, { Sparkline } from "./MarketHistory";
import MarketCalendar from "./MarketCalendar";
import "./MarketOverview.css";

const metrics = [
  ["spy", "S&P 500", "SPY"], ["qqq", "Nasdaq-100", "QQQ"], ["sector_breadth", "Sector breadth", "Breadth"],
  ["vix", "S&P 500 volatility", "VIX"], ["vxn", "Nasdaq volatility", "VXN"], ["cape", "Shiller P/E", "CAPE"],
  ["treasury10y", "10-year Treasury", "10Y"], ["yield_curve", "Yield curve", "10Y − 2Y"], ["effr", "Fed funds rate", "EFFR"],
] as const;
const sectorsByTicker: Record<string, LucideIcon> = {
  XLC: RadioTower, XLK: Cpu, XLY: ShoppingBag, XLRE: House, XLI: Factory, XLB: Boxes,
  XLV: HeartPulse, XLF: Landmark, XLP: ShoppingBasket, XLU: Zap, XLE: Fuel,
};
const periods = [["day_pct", "1D"], ["month_pct", "1M"], ["ytd_pct", "YTD"]] as const;

function SectorTable({ sectors }: { sectors: Sector[] }) {
  const [period, setPeriod] = useState<typeof periods[number][0]>("day_pct");
  const sorted = [...sectors].sort((a, b) => (b[period] ?? -Infinity) - (a[period] ?? -Infinity));
  const scale = Math.max(0.01, ...sectors.map(s => Math.abs(s[period] ?? 0)));
  const up = sectors.filter(s => (s[period] ?? 0) > 0).length;
  const down = sectors.filter(s => (s[period] ?? 0) < 0).length;
  const flat = sectors.filter(s => s[period] === 0).length;
  return <section className="market-panel market-sectors">
    <div className="market-panel-head">
      <h2>Sector performance</h2>
      {up + down + flat > 0 && <div className="market-participation" aria-label="Sector direction">
        <span className="market-up">{up} up</span>
        {flat > 0 && <span>{flat} flat</span>}
        <span className="market-down">{down} down</span>
      </div>}
      <div className="market-segment" aria-label="Sector return period">
        {periods.map(([id, label]) =>
          <button key={id} type="button" aria-pressed={period === id} onClick={() => setPeriod(id)}>{label}</button>)}
      </div>
    </div>
    {sorted.map(s => {
      const v = s[period];
      const chart = tradingViewChart(s.ticker);
      const Icon = sectorsByTicker[s.ticker];
      return <div key={s.ticker} className="market-sector-row">
        <span>{Icon && <Icon aria-hidden="true"/>}{s.name}</span>
        <small>{chart ? <a href={chart} target="_blank" rel="noreferrer" aria-label={`View ${s.ticker} on TradingView`}>{s.ticker}</a> : s.ticker}</small>
        <i className="market-bar-track" aria-hidden="true">
          <i className={v != null && v < 0 ? "neg" : "pos"} style={{width: (Math.abs(v ?? 0) / scale * 50) + "%"}}/>
        </i>
        <b className={v ? (v < 0 ? "market-down" : "market-up") : undefined}>{signedPct(v)}</b>
      </div>;
    })}
  </section>;
}

// A preview has enough closes for sparklines, but never use it for chart percentiles.
function FullHistory({ id, snapshot, drawdown, revision }: {
  id: string; snapshot: string; drawdown: boolean; revision?: number;
}) {
  const { histories } = useTabCache();
  const [entry, setEntry] = useState(() => {
    const cached = histories.get(id);
    if (cached || id !== "cape") return cached;
    const series = savedCape(snapshot);
    return series && { snapshot, series };
  });
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (entry?.snapshot === snapshot) return;
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    async function load() {
      try {
        const series = await fetchJson<Indicator>("/api/market/history/" + encodeURIComponent(id), signal);
        if (signal.aborted) return;
        if (series.id !== id || !Array.isArray(series.history) || !series.history.length) {
          throw new Error("Missing indicator history");
        }
        const next = { snapshot, series };
        histories.set(id, next);
        if (id === "cape") rememberCape(snapshot, series);
        setEntry(next);
      } catch {
        if (!signal.aborted) setFailed(true);
      }
    }
    void load();
    return () => controller.abort();
  }, [entry, histories, id, snapshot, revision]);
  const indicator = useMemo(() => drawdown ? drawdownSeries(entry?.series) : entry?.series, [entry, drawdown]);
  if (!indicator || failed) return <section className="market-panel market-history market-wait" role="status">
    <h2>Indicator history</h2>
    <p>{failed ? "History unavailable. Refresh to retry." : "Loading market history…"}</p>
  </section>;
  return <MarketHistory indicator={indicator}/>;
}

type Props = {
  data: MarketSnapshot | null; loading: boolean; error: string;
  saved?: boolean;
  onRefresh: () => void;
  revision?: number;
};

export default function MarketOverview({ data, loading, error, saved, onRefresh, revision }: Props) {
  const [focus, setFocus] = useState("cape");
  const today = todayEastern();
  const { indicators, spy, qqq, marketDate } = useMemo(() => {
    const indicators = new Map(data?.indicators.map(series => [series.id, series]));
    const spy = indicators.get("spy");
    const qqq = indicators.get("qqq");
    const marketDate = [spy?.as_of ?? "", qqq?.as_of ?? ""].sort()[1];
    // A hosted snapshot can outlive the sentiment feed's seven-day fallback.
    const day = indicators.get("fear_greed")?.as_of;
    if (!day || day > today || Date.parse(today) - Date.parse(day) > 7 * 86_400_000) {
      indicators.delete("fear_greed");
    }
    return { indicators, spy: drawdownSeries(spy), qqq: drawdownSeries(qqq), marketDate };
  }, [data, today]);
  const selected = focus === spy?.id ? spy : focus === qqq?.id ? qqq : indicators.get(focus);
  const sourceId = focus === spy?.id ? "spy" : focus === qqq?.id ? "qqq" : focus;
  return <main className="market-shell">
    <header className="market-title-row">
      <h1>Market overview</h1>
      {saved && <span className="market-saved" role="status">Saved overview</span>}
      <button className="market-refresh" type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh market data">
        <RefreshCw size={15} aria-hidden="true"/><span>{loading ? "Updating…" : "Refresh"}</span>
      </button>
    </header>
    {error && <p className="market-issue" role="alert">Market refresh failed. {error}</p>}
    <div className="panel market-columns">
      <MarketHighlights sentiment={indicators.get("fear_greed")} spy={spy} qqq={qqq}
        marketDate={marketDate} today={today}
        focus={focus} onFocusChange={setFocus}/>
      <section className="market-panel market-indicators" aria-label="Market indicators">
        <div className="market-indicator-head">
          <h2>Market indicators</h2><span>Value</span><span>Change</span>
        </div>
        <div className="market-tape">{metrics.map(([id, label, symbol]) => {
          const series = indicators.get(id);
          const change = series?.unit === "usd" ? series.change_pct : series?.change;
          return <button key={id} className="market-metric" type="button"
            aria-label={"View " + label + " history"} aria-pressed={focus === id}
            data-trend={change ? (change > 0 ? "up" : "down") : undefined}
            onClick={() => setFocus(id)}>
            <span className="market-symbol"><b>{symbol}</b><span>{id === "sector_breadth" ? "Above 50-day avg" : label}</span></span>
            <strong>{series ? level(series.value, series.unit) : "—"}</strong>
            <span className="market-change">{series ? changeLabel(series) : "—"}</span>
            {series && <Sparkline points={series.history}/>}
          </button>;
        })}</div>
      </section>
      {selected && data?.partial_history?.includes(sourceId) ?
        <FullHistory key={focus} id={sourceId} snapshot={data.as_of} drawdown={selected.unit === "drawdown"} revision={revision}/> :
        selected && (selected.value !== null || selected.history.length > 0) ? <MarketHistory indicator={selected} key={selected.id}/> :
        <section className="market-panel market-history market-wait" role="status">
          <h2>Indicator history</h2><p>{loading ? "Loading market history…" : "Market history is unavailable."}</p>
        </section>}
      {data ? <SectorTable sectors={data.sectors}/> :
        <section className="market-panel market-sectors market-wait" aria-busy={loading}>
          <h2>Sector performance</h2><p>{loading ? "Loading sector returns…" : "Sector returns are unavailable."}</p>
        </section>}
      <MarketCalendar revision={revision}/>
    </div>
  </main>;
}
