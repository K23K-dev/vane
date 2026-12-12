import { useId, useMemo, useState } from "react";
import { ArrowUpRight, Info, TrendingDown, TrendingUp } from "lucide-react";
import { changeLabel, level, observationDate, sentimentLabel, signedPct, type Indicator, type Observation } from "../lib/market";
import { drawdownLabel, type Drawdown, type DrawdownPoint } from "../lib/drawdown";
import { formatDate, money } from "../lib/format";
import { tradingViewChart } from "../lib/tradingView";
import { candleDate, CandleDetails, CandleMarks, candleX, ChartMode, useCandles } from "./MarketCandles";

const dayMs = 86_400_000;

// Keep each original observation selectable, even when several share a pixel.
function firstAtOrAfter(points: Observation[], target: number) {
  let low = 0;
  let high = points.length;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (Date.parse(points[mid].date) < target) low = mid + 1;
    else high = mid;
  }
  return low;
}

function monthsBefore(date: string, months: number) {
  const cutoff = new Date(date);
  const day = cutoff.getUTCDate();
  cutoff.setUTCMonth(cutoff.getUTCMonth() - months);
  if (cutoff.getUTCDate() !== day) cutoff.setUTCDate(0); // Clamp to the last day of a shorter month.
  return cutoff.getTime();
}

function rangeStarts(history: Observation[]) {
  const starts = new Map<number, number>();
  const latest = history.at(-1);
  if (!latest) return starts;
  let previous = history.length - 1;
  const periods = latest.open == null ? [12, 24, 60, 120, 360] : [1, 3, 12, 24, 60, 120, 360];
  for (const months of periods) {
    const start = firstAtOrAfter(history, monthsBefore(latest.date, months));
    if (!start) break; // The entire history is already available under All.
    if (start < previous) {
      starts.set(months, start);
      previous = start;
    }
  }
  return starts;
}

export function Sparkline({ points, drawdown = false }: { points: Observation[]; drawdown?: boolean }) {
  const gradient = useId();
  const tail = points.slice(drawdown ? -63 : -28);
  if (tail.length < 2) return null;
  const values = tail.map(point => point.value);
  const min = Math.min(...values);
  const max = drawdown ? 0 : Math.max(...values);
  const span = max - min || 1;
  const path = values.map((v, i) => (i === 0 ? "M" : "L") + (i * 80 / (values.length - 1)).toFixed(1) + "," + (3 + 22 * (max - v) / span).toFixed(1)).join(" ");
  const anchor = drawdown ? 3 : 30;
  return <svg className="market-spark" viewBox="0 0 80 30" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id={gradient} x1="0" y1={drawdown ? 1 : 0} x2="0" y2={drawdown ? 0 : 1}>
      <stop stopColor="currentColor" stopOpacity=".19"/><stop offset="1" stopColor="currentColor" stopOpacity="0"/>
    </linearGradient></defs>
    <path d={path + " L80," + anchor + " L0," + anchor + " Z"} fill={`url(#${gradient})`}/>
    <path d={path} className="market-spark-line"/>
  </svg>;
}

function historicalRanks(history: Observation[], current: Observation, kind: "valuation" | "volatility") {
  const daily = kind === "volatility";
  const periods = daily ? [1, 5, null] : [10, 30, null];
  const end = firstAtOrAfter(history, Date.parse(current.date));
  // Extend the same count backwards as the window grows. Never include the selected day.
  let cursor = end;
  let below = 0;
  return periods.map(years => {
    const cutoff = years ? monthsBefore(current.date, years * 12) : 0;
    const start = years ? firstAtOrAfter(history, cutoff) : 0;
    while (cursor > start) {
      cursor--;
      if (history[cursor].value < current.value) below++;
    }
    const count = end - start;
    // Allow a long weekend at the anniversary, but reject sparse daily histories.
    const complete = !years || (daily
      ? count >= 240 * years && Date.parse(history[start].date) <= cutoff + 4 * dayMs
      : Date.parse(history[0]?.date) <= cutoff);
    const rank = complete && count > 0 ? Math.round(100 * below / count) : null;
    const label = years ? years === 1 ? "1 year" : years + " years" : "Since " + history[0]?.date.slice(0, 4);
    return { label, rank };
  });
}

export function valuationRanks(history: Observation[], current: Observation) {
  return historicalRanks(history, current, "valuation");
}

export function volatilityRanks(history: Observation[], current: Observation) {
  return historicalRanks(history, current, "volatility");
}

// Prefer a few round reference levels over fractions of the observed high and low.
function priceTicks(min: number, max: number) {
  if (min > max) return [];
  if (min === max) return [min];
  const target = Math.max(.01, (max - min) / 5);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 2.5, 5, 10].map(n => n * magnitude).find(n => n >= target) ?? target;
  const first = Math.ceil(min / step);
  const last = Math.floor(max / step);
  return Array.from({length: last - first + 1}, (_, i) => (first + i) * step);
}

function HistoricalPercentiles({ indicator, current }: { indicator: Indicator; current: Observation }) {
  const {id, history} = indicator;
  const isCape = id === "cape";
  const calculate = isCape ? valuationRanks : volatilityRanks;
  const ranks = useMemo(() => calculate(history, current), [calculate, history, current]);
  const method = isCape
    ? "Share of earlier monthly Shiller P/E readings below the displayed value"
    : "Share of " + id.toUpperCase() + " daily closes before the selected day that were strictly below its close.";
  return <div className="market-valuation" role="group"
    aria-label={isCape ? "Historical valuation percentiles" : "Historical volatility percentiles"}>
    <span className="market-valuation-title" title={method}>
      {isCape ? "Valuation percentile" : "Volatility percentile"} <Info size={14} aria-hidden="true"/>
    </span>
    {ranks.map(({label, rank}) => <div key={label}>
      <span>{label}</span><b>{rank === null ? "—" : rank + "%"}</b>
      <i aria-hidden="true">{rank !== null && <i style={{width: rank + "%"}}/>}</i>
    </div>)}
  </div>;
}

function DrawdownDetails({ point }: { point: DrawdownPoint }) {
  return <dl className="market-context" aria-label="Drawdown details">
    <div><dt>Close</dt><dd>{money(point.close)}</dd></div>
    <div><dt>52-week high</dt><dd>{money(point.peak)}</dd></div>
    <div><dt>High date</dt><dd>{formatDate(point.peakDate)}</dd></div>
  </dl>;
}

function SentimentDetails({ history, current }: { history: Observation[]; current: Observation }) {
  const end = Date.parse(current.date);
  // Compare with the nearest published session on or before each target.
  const comparisons = [["Previous close", 1], ["1 week ago", 7], ["30 days ago", 30]] as const;
  return <dl className="market-context" aria-label="Earlier sentiment">
    {comparisons.map(([name, offset]) => {
      const target = end - offset * dayMs;
      const point = history[firstAtOrAfter(history, target + dayMs) - 1];
      const available = point && target - Date.parse(point.date) <= 4 * dayMs;
      return <div key={name}>
        <dt>{name}</dt>
        <dd>{available ? <>{point.value.toFixed(1)} <span data-rating={point.rating}>{sentimentLabel(point.rating)}</span></> : "—"}</dd>
      </div>;
    })}
  </dl>;
}

function chartScale(values: number[], kind: string) {
  if (kind === "fear_greed") return { min: 0, max: 100, ticks: [0, 25, 50, 75, 100] };
  if (kind === "count") return { min: 0, max: 11, ticks: [0, 2, 5, 8, 11] };
  const min = kind === "drawdown" ? Math.min(-1, ...values) : Math.min(...values);
  const max = kind === "drawdown" ? 0 : Math.max(...values);
  return { min, max, ticks: priceTicks(min, max) };
}

export default function MarketHistory({ indicator }: { indicator: Indicator | Drawdown }) {
  const isCape = indicator.id === "cape";
  const isSentiment = indicator.id === "fear_greed";
  const isDrawdown = indicator.unit === "drawdown";
  const [selected, setSelected] = useState<number | null>(isCape ? null : 60);
  const [hover, setHover] = useState<number | null>(null);
  const gradient = useId().replace(/:/g, "");
  const all = indicator.history;
  const end = Date.parse(all.at(-1)?.date ?? "");
  const ranges = useMemo(() => rangeStarts(all), [all]);
  const start = selected ? ranges.get(selected) : undefined;
  const months = start === undefined ? null : selected;
  const points = useMemo(() => start ? all.slice(start) : all, [all, start]);
  const { plot, chart, available, selectMode } = useCandles(points);
  const last = (chart?.bars.length ?? points.length) - 1;
  const currentIndex = Math.min(hover ?? last, last);
  const candle = chart?.bars[currentIndex];
  const current = candle ?? points[currentIndex];
  const drawdown = isDrawdown ? indicator.history[(start ?? 0) + currentIndex] : undefined;
  const externalChart = tradingViewChart(indicator.id);
  const x0 = Date.parse(points[0]?.date ?? "");
  const dx = Math.max(1, end - x0);
  const {ticks, path, x, y} = useMemo(() => {
    const values = chart ? chart.bars.flatMap(bar => [bar.low, bar.high]) : points.map(point => point.value);
    const { min, max, ticks } = chartScale(values, isSentiment ? "fear_greed" : indicator.unit);
    const range = Math.max(max - min, 0.01);
    const x = (point: Observation) => 1 + 998 * (Date.parse(point.date) - x0) / dx;
    const y = (value: number) => 133 - 125 * (value - min) / range;
    const path = chart ? "" : points.map((point, index) =>
      (index ? "L" : "M") + x(point).toFixed(2) + "," + y(point.value).toFixed(2)
    ).join(" ");
    return { ticks, path, x, y };
  }, [points, x0, dx, indicator.unit, isSentiment, chart]);
  const crosshair = chart && candle ? candleX(candle, chart.slots) : current ? x(current) : null;
  const markerY = current ? y(current.value) : null;
  const change = candle ? (candle.value / candle.open - 1) * 100
    : indicator.unit === "usd" ? indicator.change_pct : indicator.change;
  const dates = useMemo(() => {
    if (points.length < 2) return [];
    if (chart) return chart.labels;
    if (dx >= 3 * 365 * dayMs) {
      const first = new Date(x0).getUTCFullYear();
      const span = new Date(end).getUTCFullYear() - first;
      const count = span === 10 ? 5 : Math.min(6, span);
      return Array.from({length: count + 1}, (_, i) => ({
        label: String(first + Math.round(i * span / count)), left: 100 * i / count,
      }));
    }
    const short = dx < 6 * 31 * dayMs;
    const format = new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: short ? "numeric" : undefined, year: short ? undefined : "numeric", timeZone: "UTC",
    });
    const count = Math.max(1, Math.min(6, Math.floor(dx / dayMs)));
    return Array.from({length: count + 1}, (_, i) => ({ label: format.format(x0 + i * dx / count), left: 100 * i / count }));
  }, [x0, end, dx, points.length, chart]);
  function selectPointer(event: React.PointerEvent<SVGSVGElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (!width) return;
    const fraction = Math.max(0, Math.min(1, (event.clientX - left) / width));
    if (chart) {
      const slot = Math.min(chart.slots - 1, Math.floor(fraction * chart.slots));
      const index = chart.bars.findIndex(bar => bar.slot === slot);
      setHover(index === -1 ? null : index);
      return;
    }
    const target = x0 + fraction * dx;
    const next = Math.min(firstAtOrAfter(points, target), points.length - 1);
    const prior = Math.max(0, next - 1);
    setHover(target - Date.parse(points[prior].date) < Date.parse(points[next].date) - target ? prior : next);
  }
  function selectKey(event: React.KeyboardEvent<SVGSVGElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const step = event.key === "ArrowLeft" ? -1 : 1;
    setHover(Math.max(0, Math.min(last, currentIndex + step)));
  }
  const reading = current?.value ?? indicator.value;
  return <section className="market-panel market-history" aria-label={indicator.label + " history"}
    data-chart={chart ? "candles" : isDrawdown ? "drawdown" : isSentiment ? "sentiment" : undefined}>
    <div className="market-history-top">
      <div className="market-history-heading">
        <h2>{isCape ? "Shiller P/E" : indicator.label}{isCape && <span aria-hidden="true">CAPE</span>}</h2>
        {available && <ChartMode candles={!!chart} onChange={mode => { selectMode(mode); setHover(null); }}/>}
      </div>
      {ranges.size > 0 && <div className="market-range" role="group" aria-label="Chart period">
        {[...ranges.keys(), null].map(n => <button key={n ?? "all"} type="button" aria-pressed={months === n}
          onClick={() => { setSelected(n); setHover(null); }}>{!n ? "All" : n < 12 ? n + "M" : n / 12 + "Y"}</button>)}
      </div>}
    </div>
    <div className="market-reading">
      <strong>{reading == null ? "—" : isDrawdown ? drawdownLabel(reading) : isSentiment ? reading.toFixed(1) : level(reading, indicator.unit)}</strong>
      {isSentiment && current && <span className="sentiment-rating" data-rating={current.rating}>{sentimentLabel(current.rating)}</span>}
      {!isDrawdown && change != null && change !== 0 && (candle || !current || current === points.at(-1)) &&
        <span className={change < 0 ? "market-down" : "market-up"} title={candle ? "Change from open to close" : undefined}>
          {change < 0 ? <TrendingDown aria-hidden="true"/> : <TrendingUp aria-hidden="true"/>}
          {candle ? signedPct(change) : changeLabel(indicator)}
        </span>}
      {(current || indicator.as_of) && <span>{candle ? candleDate(candle) : observationDate(current?.date ?? indicator.as_of, isCape)}</span>}
    </div>
    {candle && chart && <CandleDetails bar={candle} interval={chart.interval}/>}
    {points.length > 1 && <>
      <div className="market-chart-layout">
        <div className="market-plot" ref={plot}>
        <svg viewBox="0 0 1000 145" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={indicator.label + " history. " + (chart ? chart.interval + " candlesticks. " : "") + "Use left and right arrow keys to explore observations."}
          onPointerMove={selectPointer} onPointerDown={selectPointer} onKeyDown={selectKey}
          onPointerLeave={event => { if (event.pointerType !== "touch") setHover(null); }} onBlur={() => setHover(null)}>
          {isSentiment && <>
            <rect y={y(100)} width="1000" height={y(75) - y(100)} fill="var(--purchase)" opacity=".065"/>
            <rect y={y(25)} width="1000" height={y(0) - y(25)} fill="var(--sale)" opacity=".065"/>
          </>}
          {ticks.map(tick => <line key={tick} x1="0" x2="1000" y1={y(tick)} y2={y(tick)} className="market-chart-grid"/>)}
          {hover != null && crosshair != null && <line x1={crosshair} x2={crosshair} y1="0" y2="145" className="market-crosshair" />}
          {chart ? <CandleMarks chart={chart} y={y}/> : <>
            {!isSentiment && <>
              <defs><linearGradient id={gradient} x1="0" x2="0" y1={isDrawdown ? 1 : 0} y2={isDrawdown ? 0 : 1}>
                <stop stopColor="var(--chart-color)" stopOpacity=".4"/>
                <stop offset=".65" stopColor="var(--chart-color)" stopOpacity=".12"/>
                <stop offset="1" stopColor="var(--chart-color)" stopOpacity=".015"/>
              </linearGradient></defs>
              <path d={path + (isDrawdown ? " L999,8 L1,8 Z" : " L999,145 L1,145 Z")} fill={"url(#" + gradient + ")"} />
            </>}
            <path d={path} className="market-chart-line" />
          </>}
        </svg>
        {!chart && crosshair != null && markerY != null && <i className="market-point" aria-hidden="true" style={{left: (crosshair / 10) + "%", top: (markerY / 145 * 100) + "%"}}/>}
        </div>
        <div className="market-y-labels" aria-hidden="true">{ticks.map(tick =>
          <span key={tick} style={{top: (y(tick) / 145 * 100) + "%"}}>
            {tick.toFixed(indicator.unit === "percent" ? 2 : Number.isInteger(tick) ? 0 : 2)}{isDrawdown && "%"}
          </span>)}</div>
      </div>
      <div className="market-x-labels" aria-hidden="true">{dates.map(({label, left}) =>
        <span key={left} style={{left: left + "%"}}>{label}</span>
      )}</div>
    </>}
    {drawdown && <DrawdownDetails point={drawdown}/>}
    {current && isSentiment && <SentimentDetails history={all} current={current}/>}
    {!isDrawdown && current && (isCape || indicator.id === "vix" || indicator.id === "vxn") &&
      <HistoricalPercentiles indicator={indicator} current={current}/>}
    <div className="market-history-foot">
      <a href={indicator.source_url} target="_blank" rel="noreferrer"
        title={indicator.id === "effr" ? indicator.note ?? undefined : undefined}>
        {indicator.source}<ArrowUpRight size={13} aria-hidden="true"/>
      </a>
      {externalChart && <a href={externalChart} target="_blank" rel="noreferrer" aria-label={`View ${indicator.label} on TradingView`}>TradingView<ArrowUpRight size={13} aria-hidden="true"/></a>}
    </div>
  </section>;
}
