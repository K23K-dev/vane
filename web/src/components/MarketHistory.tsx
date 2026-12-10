import { useId, useMemo, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { level, observationDate, type Indicator, type Observation } from "../lib/market";
import { tradingViewChart } from "../lib/tradingView";

export function Sparkline({ points }: { points: Observation[] }) {
  const tail = points.slice(-28);
  if (tail.length < 2) return null;
  const values = tail.map(point => point.value);
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const path = values.map((v, i) => (i === 0 ? "M" : "L") + (i * 80 / (values.length - 1)).toFixed(1) + "," + (25 - 22 * (v - min) / span).toFixed(1)).join(" ");
  return <svg className="market-spark" viewBox="0 0 82 29" aria-hidden="true"><path d={path} /></svg>;
}

export default function MarketHistory({ indicator }: { indicator: Indicator }) {
  const [years, setYears] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const gradient = useId().replace(/:/g, "");
  const all = indicator.history;
  const end = Date.parse(all.at(-1)?.date ?? "");
  const start = Date.parse(all[0]?.date ?? "");
  const points = useMemo(() => {
    if (!years) return all;
    const cutoff = new Date(end);
    cutoff.setUTCFullYear(cutoff.getUTCFullYear() - years);
    return all.filter(point => Date.parse(point.date) >= cutoff.getTime());
  }, [all, end, years]);
  const current = points[Math.min(hover ?? points.length - 1, points.length - 1)];
  const isCape = indicator.id === "cape";
  const externalChart = tradingViewChart(indicator.id);
  const x0 = Date.parse(points[0]?.date ?? "");
  const dx = Math.max(1, end - x0);
  const {min, max, path, rank} = useMemo(() => {
    const values = points.map(point => point.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const range = Math.max(max - min, 0.01);
    const path = points.map((point, index) => {
      const x = 1 + 998 * (Date.parse(point.date) - x0) / dx;
      const y = 133 - 125 * (point.value - min) / range;
      return (index ? "L" : "M") + x.toFixed(1) + "," + y.toFixed(1);
    }).join(" ");
    const latest = indicator.value;
    const rank = latest != null && values.length ? Math.round(100 * values.filter(value => value < latest).length / values.length) : null;
    return { min, max, path, rank };
  }, [points, x0, dx, indicator.value]);
  const crosshair = current ? 1 + 998 * (Date.parse(current.date) - x0) / dx : null;
  const markerY = current ? 133 - 125 * (current.value - min) / Math.max(max - min, 0.01) : null;
  const spanYears = (end - start) / (365.25 * 86400000);
  const ranges = [1, 10, 30].filter(n => spanYears > n * 1.03);
  function selectNearest(fraction: number) {
    const target = x0 + Math.max(0, Math.min(1, fraction)) * dx;
    let low = 0;
    let high = points.length - 1;
    while (low < high) {
      const mid = Math.floor((low + high) / 2);
      if (Date.parse(points[mid].date) < target) low = mid + 1;
      else high = mid;
    }
    const prior = Math.max(0, low - 1);
    setHover(Math.abs(Date.parse(points[prior].date) - target) < Math.abs(Date.parse(points[low].date) - target) ? prior : low);
  }
  return <section className="market-history" aria-label={indicator.label + " history"}>
    <div className="market-history-top">
      <h2>{isCape ? "Shiller P/E" : indicator.label}</h2>
      {ranges.length > 0 && <div className="market-range" aria-label="Chart period">{[...ranges, null].map(n => <button key={n ?? "all"} type="button" aria-pressed={years === n} onClick={() => { setYears(n); setHover(null); }}>{n ? n + "Y" : "All"}</button>)}</div>}
    </div>
    <div className="market-reading">
      <strong>{level(current?.value ?? indicator.value, indicator.unit)}</strong>
      {hover != null && current && <span>{observationDate(current.date, isCape)}</span>}
    </div>
    {points.length > 1 && <>
      <div className="market-chart-layout">
        <div className="market-plot">
        <svg viewBox="0 0 1000 145" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={indicator.label + " history. Use left and right arrow keys to explore observations."}
          onPointerMove={event => { const bounds = event.currentTarget.getBoundingClientRect(); selectNearest((event.clientX - bounds.left) / bounds.width); }}
          onPointerDown={event => { const bounds = event.currentTarget.getBoundingClientRect(); selectNearest((event.clientX - bounds.left) / bounds.width); }}
          onPointerLeave={() => setHover(null)} onBlur={() => setHover(null)}
          onKeyDown={event => { if (event.key === "ArrowLeft" || event.key === "ArrowRight") { event.preventDefault(); setHover(Math.max(0, Math.min(points.length - 1, (hover ?? points.length - 1) + (event.key === "ArrowLeft" ? -1 : 1)))); } }}>
          <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#77e5aa" stopOpacity=".28"/><stop offset="100%" stopColor="#77e5aa" stopOpacity=".015"/></linearGradient></defs>
          {[8,39.25,70.5,101.75,133].map(row => <line key={row} x1="0" x2="1000" y1={row} y2={row} className="market-chart-grid" />)}
          <path d={path + " L999,145 L1,145 Z"} fill={"url(#" + gradient + ")"} />
          <path d={path} className="market-chart-line" />
          {hover != null && crosshair != null && <line x1={crosshair} x2={crosshair} y1="0" y2="145" className="market-crosshair" />}
        </svg>
        {crosshair != null && markerY != null && <i className="market-point" aria-hidden="true" style={{left: (crosshair / 10) + "%", top: (markerY / 145 * 100) + "%"}}/>}
        </div>
        <div className="market-y-labels" aria-hidden="true">{[1,.75,.5,.25,0].map(ratio => <span key={ratio}>{(min + (max-min)*ratio).toFixed(indicator.unit === "percent" ? 2 : 1)}</span>)}</div>
      </div>
      <div className="market-x-labels" aria-hidden="true">{[0, 0.5, 1].map(ratio => <span key={ratio}>{new Date(x0+ratio*dx).toLocaleDateString("en-US", {month: dx < 3 * 365 * 86400000 ? "short" : undefined, year:"numeric",timeZone:"UTC"})}</span>)}</div>
    </>}
    <div className="market-history-foot">
      {rank != null && isCape && <span className="market-percentile"><b>{rank}%</b> Percentile in range</span>}
      <div className="market-history-links">
        <a href={indicator.source_url} target="_blank" rel="noreferrer">{indicator.source}<ArrowUpRight size={13} aria-hidden="true"/></a>
        {externalChart && <a href={externalChart} target="_blank" rel="noreferrer" aria-label={`View ${indicator.label} on TradingView`}>TradingView<ArrowUpRight size={13} aria-hidden="true"/></a>}
      </div>
    </div>
  </section>;
}
