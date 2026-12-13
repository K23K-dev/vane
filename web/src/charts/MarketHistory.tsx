import { useId, useMemo, useState, type ReactNode } from "react";
import { ArrowUpRight, Info, TrendingDown, TrendingUp } from "lucide-react";
import { changeLabel, level, observationDate, sentimentLabel, type Indicator, type Observation } from "../lib/market";
import { drawdownLabel, type Drawdown, type DrawdownPoint } from "./drawdown";
import { formatDate, money, signedPct } from "../lib/format";
import { tradingViewChart } from "../lib/tradingView";
import { candleDate, CandleDetails, CandleMarks, candleX, ChartMode, useCandles } from "./MarketCandles";
import { AveragePaths, BitcoinControls, CycleGuide, useBitcoinOverlays, useBitcoinSettings } from "./BitcoinOverlays";
import { debtAmount, marginPath, marginSeries, MarginStats } from "./MarginDebt";
import { dateTicks, logPriceTicks, priceTicks } from "./axes";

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

function DrawdownDetails({ point, id, live }: { point: DrawdownPoint; id: string; live: boolean }) {
  return <dl className="market-context" aria-label="Drawdown details">
    <div><dt>{live ? "Latest price" : "Close"}</dt><dd>{money(point.close)}</dd></div>
    <div><dt>{id === "btc_ath" ? "All-time high" : "52-week high"}</dt><dd>{money(point.peak)}</dd></div>
    <div><dt>High date</dt><dd>{formatDate(point.peakDate)}</dd></div>
  </dl>;
}

function SentimentDetails({ history, current, crypto }: { history: Observation[]; current: Observation; crypto: boolean }) {
  const end = Date.parse(current.date);
  // Compare with the nearest published session on or before each target.
  const comparisons = [[crypto ? "1 day ago" : "Previous close", 1], ["1 week ago", 7], ["30 days ago", 30]] as const;
  return <dl className="market-context" aria-label="Earlier sentiment">
    {comparisons.map(([name, offset]) => {
      const target = end - offset * dayMs;
      const point = history[firstAtOrAfter(history, target + dayMs) - 1];
      const available = point && target - Date.parse(point.date) <= (crypto ? 0 : 4 * dayMs);
      return <div key={name}>
        <dt>{name}</dt>
        <dd>{available ? <>{point.value.toFixed(crypto ? 0 : 1)} <span data-rating={point.rating}>{sentimentLabel(point.rating)}</span></> : "—"}</dd>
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

export type LineOverlay = {
  points: Observation[];
  currentIndex: number;
  left: (point: Observation) => number;
  top: (price: number) => number;
  select: (index: number | null) => void;
};

type Props = {
  indicator: Indicator | Drawdown;
  spy?: Indicator;
  renderOverlay?: (plot: LineOverlay) => ReactNode;
};

export default function MarketHistory({ indicator, spy, renderOverlay }: Props) {
  const isCape = indicator.id === "cape";
  const margin = useMemo(() => indicator.id === "margin_debt"
    ? marginSeries(indicator.history, spy?.history) : null, [indicator.id, indicator.history, spy]);
  const [showGrowth, setShowGrowth] = useState(true);
  const canCompare = margin && margin.annual.length > 1 && margin.annual.at(-1)?.date === indicator.history.at(-1)?.date;
  const compare = canCompare && showGrowth;
  const isCryptoSentiment = indicator.id === "crypto_fear_greed";
  const isSentiment = indicator.id === "fear_greed" || isCryptoSentiment;
  const isBitcoin = indicator.id === "btc";
  const isDrawdown = indicator.unit === "drawdown";
  const bitcoin = useBitcoinSettings(isBitcoin);
  const cycle = isBitcoin && bitcoin.settings.cycle;
  const logScale = cycle && bitcoin.settings.log;
  const [period, setPeriod] = useState<number | null>(isCape ? null : isBitcoin ? 3 : 60);
  const [cyclePeriod, setCyclePeriod] = useState<number | null>(null);
  const selected = cycle ? cyclePeriod : period;
  const setSelected = cycle ? setCyclePeriod : setPeriod;
  const [hover, setHover] = useState<number | null>(null);
  const gradient = useId().replace(/:/g, "");
  const all = compare ? margin.annual : indicator.history;
  const end = Date.parse(all.at(-1)?.date ?? "");
  const ranges = useMemo(() => rangeStarts(all), [all]);
  const start = selected ? ranges.get(selected) : undefined;
  const months = start === undefined ? null : selected;
  const points = useMemo(() => start ? all.slice(start) : all, [all, start]);
  const { plot, chart, available, selectMode } = useCandles(points);
  const overlays = useBitcoinOverlays(isBitcoin ? all : undefined, points, chart, bitcoin);
  const lines = overlays.lines;
  const last = (chart?.bars.length ?? points.length) - 1;
  const currentIndex = Math.min(hover ?? last, last);
  const candle = chart?.bars[currentIndex];
  const current = candle ?? points[currentIndex];
  const debt = current && margin?.readings.get(current.date);
  const isLatestBTC = (isBitcoin || indicator.id.startsWith("btc_")) && current?.date === new Date().toISOString().slice(0, 10);
  const rolling = isBitcoin && isLatestBTC && (!candle || hover == null);
  const drawdown = isDrawdown ? indicator.history[(start ?? 0) + currentIndex] : undefined;
  const externalChart = tradingViewChart(indicator.id);
  const x0 = Date.parse(points[0]?.date ?? "");
  const dx = Math.max(1, end - x0);
  const {ticks, path, spyPath, x, y} = useMemo(() => {
    const values = chart ? chart.bars.flatMap(bar => [bar.low, bar.high]) : points.map(point => point.value);
    const spyValue = (point: Observation) => margin?.readings.get(point.date)?.spy;
    if (compare) {
      values.push(0);
      for (const point of points) {
        const value = spyValue(point);
        if (value != null) values.push(value);
      }
    }
    for (const line of lines) {
      if (line.enabled) for (const value of line.values) if (value != null) values.push(value);
    }
    const scale = chartScale(values, isSentiment ? "fear_greed" : indicator.unit);
    const { min, max } = scale;
    const transform = logScale && min > 0 ? Math.log10 : (price: number) => price;
    const low = transform(min);
    const range = Math.max(transform(max) - low, logScale ? 1e-9 : .01);
    const ticks = logScale && min > 0 && max / min >= 5 ? logPriceTicks(min, max) : scale.ticks;
    const x = (point: Observation) => 1 + 998 * (Date.parse(point.date) - x0) / dx;
    const y = (value: number) => 133 - 125 * (transform(value) - low) / range;
    const spyPath = compare ? marginPath(points, x, y, spyValue) : "";
    const path = chart ? "" : margin ? marginPath(points, x, y, p => p.value) : points.map((point, index) =>
      (index ? "L" : "M") + x(point).toFixed(2) + "," + y(point.value).toFixed(2)
    ).join(" ");
    return { ticks, path, spyPath, x, y };
  }, [points, x0, dx, indicator.unit, isSentiment, chart, lines, logScale, margin, compare]);
  const crosshair = chart && candle ? candleX(candle, chart.slots) : current ? x(current) : null;
  const markerY = current ? y(current.value) : null;
  const change = debt ? debt.monthly : candle && !rolling ? (candle.value / candle.open - 1) * 100
    : indicator.unit === "usd" ? indicator.change_pct : indicator.change;
  const dates = useMemo(() => {
    if (points.length < 2) return [];
    if (chart) return chart.labels;
    return dateTicks(x0, end);
  }, [x0, end, points.length, chart]);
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
  const reading = debt?.balance ?? current?.value ?? indicator.value;
  return <section className="market-panel market-history" aria-label={indicator.label + " history"}
    data-chart={margin ? "margin" : chart ? "candles" : isDrawdown ? "drawdown" : isSentiment ? "sentiment" : undefined}>
    <div className="market-history-top">
      <div className="market-history-heading">
        <h2>{isCape ? "Shiller P/E" : indicator.label}{isCape && <span aria-hidden="true">CAPE</span>}</h2>
        {available && <ChartMode candles={!!chart} onChange={mode => { selectMode(mode); setHover(null); }}/>}
        {canCompare && <div className="market-segment margin-mode" role="group" aria-label="Margin debt chart">
          {[true, false].map(growth => <button key={String(growth)} type="button" aria-pressed={growth === showGrowth}
            onClick={() => { setShowGrowth(growth); setHover(null); }}>{growth ? "YoY growth" : "Balance"}</button>)}
        </div>}
      </div>
      {ranges.size > 0 && <div className="market-range" role="group" aria-label="Chart period">
        {[...ranges.keys(), null].map(n => <button key={n ?? "all"} type="button" aria-pressed={months === n}
          onClick={() => { setSelected(n); setHover(null); }}>{!n ? "All" : n < 12 ? n + "M" : n / 12 + "Y"}</button>)}
      </div>}
    </div>
    <div className="market-reading">
      <strong>{reading == null ? "—" : margin ? debtAmount(reading) : isDrawdown ? drawdownLabel(reading) : isSentiment ? reading.toFixed(isCryptoSentiment ? 0 : 1) : level(reading, indicator.unit)}</strong>
      {isSentiment && current && <span className="sentiment-rating" data-rating={current.rating}>{sentimentLabel(current.rating)}</span>}
      {!isDrawdown && change != null && change !== 0 && (debt || candle || !current || current === points.at(-1)) &&
        <span className={change < 0 ? "market-down" : "market-up"} title={candle && !rolling ? "Change from open to close" : undefined}>
          {change < 0 ? <TrendingDown aria-hidden="true"/> : <TrendingUp aria-hidden="true"/>}
          {debt ? signedPct(change) + " MoM" : candle ? signedPct(change) : changeLabel(indicator)}{rolling && " 24h"}
        </span>}
      {(current || indicator.as_of) && <span>{candle ? candleDate(candle) : observationDate(current?.date ?? indicator.as_of, isCape || !!margin)}
        {isLatestBTC ? " · In progress (UTC)" : isBitcoin ? " UTC" : ""}</span>}
    </div>
    {debt && <MarginStats reading={debt} compare={!!compare}/>}
    {candle && chart && <CandleDetails bar={candle} interval={chart.interval}/>}
    {isBitcoin && points.length > 1 && <BitcoinControls overlays={overlays} index={currentIndex} date={current?.date}
      onCycle={() => { bitcoin.toggle("cycle"); setHover(null); }}/>}
    {points.length > 1 && <>
      <div className="market-chart-layout" data-cycle={cycle || undefined}>
        <div className="market-plot" ref={plot}>
        {cycle && <CycleGuide chart={chart} first={points[0].date} last={points[points.length - 1].date}/>}
        <svg viewBox="0 0 1000 145" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={indicator.label + " history. " + (compare ? "Yearly growth compared with SPY. " : chart ? chart.interval + " candlesticks. " : "") + "Use left and right arrow keys to explore observations."}
          onPointerMove={selectPointer} onPointerDown={selectPointer} onKeyDown={selectKey}
          onPointerLeave={event => { if (event.pointerType !== "touch") setHover(null); }} onBlur={() => setHover(null)}>
          {isSentiment && <>
            <rect y={y(100)} width="1000" height={y(75) - y(100)} fill="var(--purchase)" opacity=".065"/>
            <rect y={y(25)} width="1000" height={y(0) - y(25)} fill="var(--sale)" opacity=".065"/>
          </>}
          {ticks.map(tick => <line key={tick} x1="0" x2="1000" y1={y(tick)} y2={y(tick)} className="market-chart-grid"/>)}
          {hover != null && crosshair != null && <line x1={crosshair} x2={crosshair} y1="0" y2="145" className="market-crosshair" />}
          {chart ? <CandleMarks chart={chart} y={y}/> : <>
            {!isSentiment && !margin && <>
              <defs><linearGradient id={gradient} x1="0" x2="0" y1={isDrawdown ? 1 : 0} y2={isDrawdown ? 0 : 1}>
                <stop stopColor="var(--chart-color)" stopOpacity=".4"/>
                <stop offset=".65" stopColor="var(--chart-color)" stopOpacity=".12"/>
                <stop offset="1" stopColor="var(--chart-color)" stopOpacity=".015"/>
              </linearGradient></defs>
              <path d={path + (isDrawdown ? " L999,8 L1,8 Z" : " L999,145 L1,145 Z")} fill={"url(#" + gradient + ")"} />
            </>}
            {spyPath && <path d={spyPath} className="market-chart-line margin-spy"/>}
            <path d={path} className="market-chart-line" />
          </>}
          {isBitcoin && <AveragePaths lines={lines} chart={chart} points={points} x={x} y={y}/>}
        </svg>
        {!chart && crosshair != null && markerY != null && <i className="market-point" aria-hidden="true" style={{left: (crosshair / 10) + "%", top: (markerY / 145 * 100) + "%"}}/>}
        {compare && debt?.spy != null && crosshair != null && <i className="market-point margin-spy" aria-hidden="true"
          style={{left: (crosshair / 10) + "%", top: (y(debt.spy) / 145 * 100) + "%"}}/>}
        {!chart && renderOverlay?.({
          points, currentIndex, left: point => x(point) / 10, top: price => y(price) / 145 * 100, select: setHover,
        })}
        </div>
        <div className="market-y-labels" aria-hidden="true">{ticks.map(tick =>
          <span key={tick} style={{top: (y(tick) / 145 * 100) + "%"}}>
            {margin && !compare ? debtAmount(tick) : isBitcoin && tick >= 1000 ? (tick / 1000) + "k" : tick.toFixed(indicator.unit === "percent" ? 2 : Number.isInteger(tick) ? 0 : 2)}{(isDrawdown || compare) && "%"}
          </span>)}</div>
      </div>
      <div className="market-x-labels" aria-hidden="true">{dates.map(({label, left}) =>
        <span key={left} style={{left: left + "%"}}>{label}</span>
      )}</div>
    </>}
    {drawdown && <DrawdownDetails point={drawdown} id={indicator.id} live={isLatestBTC}/>}
    {current && isSentiment && <SentimentDetails history={all} current={current} crypto={isCryptoSentiment}/>}
    {!isDrawdown && current && (isCape || indicator.id === "vix" || indicator.id === "vxn") &&
      <HistoricalPercentiles indicator={indicator} current={current}/>}
    <div className="market-history-foot">
      {compare && spyPath && spy?.source_url && <a href={spy.source_url} target="_blank" rel="noreferrer">
        SPY · {spy.source}<ArrowUpRight size={13} aria-hidden="true"/>
      </a>}
      {cycle && <a href="https://bitcoin.org/en/halving" target="_blank" rel="noreferrer">
        Halving dates<ArrowUpRight size={13} aria-hidden="true"/>
      </a>}
      <a href={indicator.source_url} target="_blank" rel="noreferrer"
        title={indicator.id === "effr" ? indicator.note ?? undefined : undefined}>
        {indicator.source}<ArrowUpRight size={13} aria-hidden="true"/>
      </a>
      {externalChart && <a href={externalChart} target="_blank" rel="noreferrer" aria-label={`View ${indicator.label} on TradingView`}>TradingView<ArrowUpRight size={13} aria-hidden="true"/></a>}
    </div>
  </section>;
}
