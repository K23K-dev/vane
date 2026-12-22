import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Info, TrendingDown, TrendingUp } from "lucide-react";
import { changeLabel, level, observationDate, sentimentLabel, type Indicator, type Observation } from "../lib/market";
import { drawdownLabel, type Drawdown, type DrawdownPoint } from "./drawdown";
import type { CtaPoint } from "./cta";
import { formatDate, money, signedPct } from "../lib/format";
import { shiftMonths } from "../lib/returns";
import { tradingViewChart } from "../lib/tradingView";
import { candleDate, CandleDetails, CandleMarks, candleX, ChartMode, useCandles } from "./MarketCandles";
import { AveragePaths, OverlayControls, CycleGuide, useAverageLines, useOverlaySettings } from "./PriceOverlays";
import { debtAmount, marginPath, marginSeries, MarginStats } from "./MarginDebt";
import { dateTicks, logPriceTicks, priceTicks } from "./axes";
import { moveCursor, pointerFraction } from "./interaction";
import { useForwardArchive } from "./useForwardArchive";
import { barTime, isVolatility, type Intraday } from "../features/market/useIntraday";

const dayMs = 86_400_000;
const chartMonths = [1, 3, 12, 24, 60, 120, 360];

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

function rangeStarts(history: Observation[], shortRanges: boolean) {
  const starts = new Map<number, number>();
  const latest = history.at(-1);
  if (!latest) return starts;
  let previous = history.length - 1;
  const periods = shortRanges || latest.open != null ? chartMonths : chartMonths.slice(2);
  for (const months of periods) {
    const start = firstAtOrAfter(history, shiftMonths(latest.date, -months));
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

export function historicalRanks(history: Observation[], current: Observation, kind: "valuation" | "volatility") {
  const daily = kind === "volatility";
  const periods = daily ? [1, 5, null] : [10, 30, null];
  // Intraday selections must exclude even the final close of their own day.
  const date = current.date.slice(0, 10);
  const end = firstAtOrAfter(history, Date.parse(date));
  // Extend the same count backwards as the window grows. Never include the selected day.
  let cursor = end;
  let below = 0;
  return periods.map(years => {
    const cutoff = years ? shiftMonths(date, -12 * years) : 0;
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

function HistoricalPercentiles({ indicator, current }: { indicator: Indicator; current: Observation }) {
  const {id, history} = indicator;
  const isCape = id === "cape";
  const kind = isCape ? "valuation" : "volatility";
  const ranks = useMemo(() => historicalRanks(history, current, kind), [history, current, kind]);
  const method = isCape
    ? "Share of earlier monthly Shiller P/E readings below the displayed value"
    : "Share of earlier " + id.toUpperCase() + " daily closes below the displayed value.";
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

function DrawdownDetails({ point, live }: { point: DrawdownPoint; live: boolean }) {
  return <dl className="market-context" aria-label="Drawdown details">
    <div><dt>{live ? "Latest price" : "Close"}</dt><dd>{money(point.close)}</dd></div>
    <div><dt>All-time high</dt><dd>{money(point.peak)}</dd></div>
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

function CtaDetails({point}: {point: CtaPoint}) {
  return <dl className="market-context cta-stats" aria-label="SPX trend model inputs">
    <div><dt>3M return</dt><dd>{signedPct(point.fast)}</dd></div>
    <div><dt>6M return</dt><dd>{signedPct(point.medium)}</dd></div>
    <div><dt>12M return</dt><dd>{signedPct(point.slow)}</dd></div>
    <div><dt>SMA crossover</dt><dd>{point.crossover === 1 ? "20D > 120D" : point.crossover === -1 ? "20D < 120D" : "20D = 120D"}</dd></div>
    <div><dt>3M volatility</dt><dd>{point.volatility.toFixed(2)}%</dd></div>
  </dl>;
}

function chartScale(values: number[], kind: string) {
  if (kind === "cta") return { min: -100, max: 100, ticks: [-100, -50, 0, 50, 100] };
  if (kind === "fear_greed") return { min: 0, max: 100, ticks: [0, 25, 50, 75, 100] };
  if (kind === "count") return { min: 0, max: 11, ticks: [0, 2, 5, 8, 11] };
  const min = kind === "drawdown" ? Math.min(-1, ...values) : Math.min(...values);
  const max = kind === "drawdown" ? 0 : Math.max(...values);
  return { min, max, ticks: priceTicks(min, max) };
}

type Props = {
  indicator: Indicator | Drawdown;
  spy?: Indicator;
  notice?: string;
  intraday?: Intraday;
  intradayOnly?: boolean;
  historyStart?: string;
  requestDaily?: () => void;
};

export default function MarketHistory({ indicator, spy, notice, intraday: session, intradayOnly, historyStart, requestDaily }: Props) {
  const isCape = indicator.id === "cape";
  const isForwardPE = indicator.id === "forward_pe";
  const isCta = indicator.id === "cta";
  const archive = useForwardArchive(isForwardPE ? indicator.history[0]?.date : undefined);
  const margin = useMemo(() => indicator.id === "margin_debt"
    ? marginSeries(indicator.history, spy?.history) : null, [indicator.id, indicator.history, spy]);
  const [showGrowth, setShowGrowth] = useState(true);
  const canCompare = margin && margin.annual.length > 1 && margin.annual.at(-1)?.date === indicator.history.at(-1)?.date;
  const compare = canCompare && showGrowth;
  const isCryptoSentiment = indicator.id === "crypto_fear_greed";
  const isSentiment = indicator.id === "fear_greed" || isCryptoSentiment;
  const isDrawdown = indicator.unit === "drawdown";
  const volatility = isVolatility(indicator.id);
  const intraday = isDrawdown ? undefined : session;
  const overlays = useOverlaySettings(indicator.id);
  const { bitcoin: isBitcoin, cycle, logScale } = overlays;
  const [period, setPeriod] = useState<number | null | "1D">();
  const [cyclePeriod, setCyclePeriod] = useState<number | null>(null);
  const day = intraday && (intradayOnly || period === "1D" || period === undefined) ? intraday : undefined;
  const selected = cycle ? cyclePeriod : period !== undefined && period !== "1D" ? period
    : isCape || isForwardPE ? null : isBitcoin ? 3 : isCta ? 12 : 60;
  const [hover, setHover] = useState<number | null>(null);
  const gradient = useId().replace(/:/g, "");
  const cursor = useRef<HTMLDivElement>(null);
  const all = useMemo(() => {
    if (archive?.length) return [...archive, ...indicator.history];
    return compare ? margin.annual : indicator.history;
  }, [archive, indicator.history, compare, margin]);
  const end = Date.parse(all.at(-1)?.date ?? "");
  const ranges = useMemo(() => rangeStarts(all, isForwardPE || isCta), [all, isForwardPE, isCta]);
  const periods = useMemo(() => {
    if (!intradayOnly) return [...ranges.keys(), null];
    if (!requestDaily || !intraday) return [];
    // Older summaries lack the start date. Actual ranges take over as soon as daily data arrives.
    const available = chartMonths.filter(n => !historyStart || shiftMonths(intraday.day, -n) > Date.parse(historyStart));
    return [...available, null];
  }, [ranges, intradayOnly, requestDaily, intraday, historyStart]);
  const loadingDaily = requestDaily && period !== undefined && period !== "1D" && !notice;
  const start = selected ? ranges.get(selected) : undefined;
  const months = start === undefined ? null : selected;
  const archiveCount = Math.max(0, (archive?.length ?? 0) - (start ?? 0));
  const points = useMemo(() => day?.bars ?? (start ? all.slice(start) : all), [all, start, day?.bars]);
  const { plot, width: plotWidth, chart, canSwitch, selectMode } = useCandles(points, day ? "intraday" : isBitcoin ? "candles" : "auto");
  useLayoutEffect(() => {
    cursor.current?.style.removeProperty("--pointer-x");
    setHover(null);
  }, [archive, chart?.interval, day?.day]);
  const visible = chart?.bars ?? points;
  const lines = useAverageLines(all, visible, {...overlays, enabled: overlays.enabled && !day});
  const last = visible.length - 1;
  const currentIndex = Math.min(hover ?? last, last);
  const onArchive = currentIndex < archiveCount;
  const candle = chart?.bars[currentIndex];
  const current = visible[currentIndex];
  const cta = isCta ? current as CtaPoint : undefined;
  const sessionTime = session?.candle && current?.date === session.day ? barTime(session.bars.at(-1)!.date) : null;
  // The current quote and sidebar use the same daily return, even when
  // today's price is part of a weekly or monthly candle.
  const liveDay = !!sessionTime && !!intraday;
  const debt = current && margin?.readings.get(current.date);
  const isBitcoinSeries = isBitcoin || indicator.id.startsWith("btc_");
  const isLatestBTC = isBitcoinSeries && current?.date === new Date().toISOString().slice(0, 10);
  const rolling = isBitcoin && isLatestBTC && (!candle || hover == null);
  const drawdown = isDrawdown ? indicator.history[(start ?? 0) + currentIndex] : undefined;
  const externalChart = tradingViewChart(indicator.id);
  const x0 = Date.parse(points[0]?.date ?? "");
  const dx = Math.max(1, end - x0);
  const {ticks, path, spyPath, archivePath, x, y} = useMemo(() => {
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
    const scale = chartScale(values, isCta ? "cta" : isSentiment ? "fear_greed" : indicator.unit);
    const { min, max } = scale;
    const transform = logScale && min > 0 ? Math.log10 : (price: number) => price;
    const low = transform(min);
    const range = Math.max(transform(max) - low, logScale ? 1e-9 : .01);
    const ticks = logScale && min > 0 && max / min >= 5 ? logPriceTicks(min, max) : scale.ticks;
    const x = (point: Observation) => 1 + 998 * (Date.parse(point.date) - x0) / dx;
    const y = (value: number) => 133 - 125 * (transform(value) - low) / range;
    const spyPath = compare ? marginPath(points, x, y, spyValue) : "";
    const line = (rows: Observation[]) => rows.map((point, index) =>
      (index ? "L" : "M") + x(point).toFixed(2) + "," + y(point.value).toFixed(2)
    ).join(" ");
    // Draw independent paths, including when both feeds cover the transition date.
    const archivePath = archiveCount ? line(points.slice(0, archiveCount)) : "";
    const path = chart ? "" : margin ? marginPath(points, x, y, p => p.value)
      : line(archiveCount ? points.slice(archiveCount) : points);
    return { ticks, path, spyPath, archivePath, x, y };
  }, [points, x0, dx, indicator.unit, isCta, isSentiment, chart, lines, logScale, margin, compare, archiveCount]);
  const crosshair = chart && candle ? candleX(candle, chart.slots) : current ? x(current) : null;
  const cursorX = `var(--pointer-x, ${(crosshair ?? 0) / 10}%)`;
  const markerY = current ? y(current.value) : null;
  const fromPrice = (base: number) => volatility ? current.value - base : (current.value / base - 1) * 100;
  const change = day ? day.previous && current ? fromPrice(day.previous) : null
    : debt ? debt.monthly : candle && !rolling && !liveDay ? fromPrice(candle.open)
    : indicator.unit === "usd" ? indicator.change_pct : indicator.change;
  const dates = useMemo(() => {
    if (chart) return chart.labels;
    if (points.length < 2) return [];
    return dateTicks(x0, end);
  }, [x0, end, points.length, chart]);
  // Hide an entire tick if the date badge can cover it anywhere within the selected candle.
  function coveredTick(left: number, label: string, index: number) {
    if (hover == null || crosshair == null) return false;
    const center = Math.max(50, Math.min(plotWidth - 50, crosshair * plotWidth / 1000));
    const offset = index === 0 ? 1 : index === dates.length - 1 ? -1 : 0;
    const halfLabel = label.length * 3.5;
    const tick = left * plotWidth / 100 + offset * halfLabel;
    return Math.abs(tick - center) < 56 + halfLabel + (chart ? plotWidth / (2 * chart.slots) : 0);
  }
  function selectPointer(event: React.PointerEvent<SVGSVGElement>) {
    const fraction = pointerFraction(event);
    if (fraction == null) return;
    if (chart) {
      // Follow the pointer within each candle without re-rendering its readings on every pixel.
      cursor.current?.style.setProperty("--pointer-x", fraction * 100 + "%");
      const slot = Math.min(chart.slots - 1, Math.floor(fraction * chart.slots));
      setHover(chart.indexBySlot.get(slot) ?? null);
      return;
    }
    // Invert the line's 1..999 SVG coordinates, including the narrow end gutters.
    const target = x0 + Math.max(0, Math.min(1, (fraction * 1000 - 1) / 998)) * dx;
    const next = Math.min(firstAtOrAfter(points, target), points.length - 1);
    const prior = Math.max(0, next - 1);
    setHover(target - Date.parse(points[prior].date) < Date.parse(points[next].date) - target ? prior : next);
  }
  function selectKey(event: React.KeyboardEvent<SVGSVGElement>) {
    const next = moveCursor(event, currentIndex, { max: last });
    if (next == null) return;
    cursor.current?.style.removeProperty("--pointer-x");
    setHover(next);
  }
  const reading = debt?.balance ?? current?.value ?? indicator.value;
  return <section className="market-panel market-history" aria-label={indicator.label + " history"}
    data-chart={isCta ? "cta" : margin ? "margin" : chart ? "candles" : isDrawdown ? "drawdown" : isSentiment ? "sentiment" : undefined}>
    {(notice || loadingDaily) && <p className="chart-notice" role="status">{notice ?? "Loading daily history…"}</p>}
    <div className="market-history-top">
      <div className="market-history-heading">
        <h2>{isCape ? "Shiller P/E" : indicator.label}
          {isCape && <span aria-hidden="true">CAPE</span>}
          {isForwardPE && <span>{archiveCount ? "SPX" : "SPX est."}</span>}
        </h2>
        {canSwitch && <ChartMode candles={!!chart} onChange={mode => { selectMode(mode); setHover(null); }}/>}
        {canCompare && <div className="market-segment margin-mode" role="group" aria-label="Margin debt chart">
          {[true, false].map(growth => <button key={String(growth)} type="button" aria-pressed={growth === showGrowth}
            onClick={() => { setShowGrowth(growth); setHover(null); }}>{growth ? "YoY growth" : "Balance"}</button>)}
        </div>}
      </div>
      {(ranges.size > 0 || intraday) && <div className="market-range" role="group" aria-label="Chart period">
        {intraday && <button type="button" aria-pressed={!!day} onClick={() => {setPeriod("1D"); setHover(null);}}>1D</button>}
        {periods.map(n => <button key={n ?? "all"} type="button" aria-pressed={!day && months === n}
          aria-busy={loadingDaily && period === n}
          onClick={() => {
            if (cycle) setCyclePeriod(n); else setPeriod(n);
            if (requestDaily) requestDaily(); else setHover(null);
          }}>{!n ? "All" : n < 12 ? n + "M" : n / 12 + "Y"}</button>)}
      </div>}
    </div>
    <div className="market-reading">
      <strong>{reading == null ? "—" : margin ? debtAmount(reading) : isDrawdown ? drawdownLabel(reading) : isSentiment ? reading.toFixed(isCryptoSentiment ? 0 : 1) : level(reading, indicator.unit)}</strong>
      {isSentiment && current && <span className="sentiment-rating" data-rating={current.rating}>{sentimentLabel(current.rating)}</span>}
      {cta && <span className={cta.value > 0 ? "market-up" : cta.value < 0 ? "market-down" : undefined}>
        {cta.value > 0 ? "Long" : cta.value < 0 ? "Short" : "Neutral"}
      </span>}
      {cta && <span>SPX {level(cta.close, "index")}</span>}
      {!isCta && !isDrawdown && change != null && change !== 0 && (debt || candle || !current || current === points.at(-1)) &&
        <span className={change < 0 ? "market-down" : "market-up"} title={day || liveDay ? "Change from previous close" : candle && !rolling ? "Change from open to close" : undefined}>
          {change < 0 ? <TrendingDown aria-hidden="true"/> : <TrendingUp aria-hidden="true"/>}
          {debt ? signedPct(change) + " MoM" : candle && !volatility ? signedPct(change) : changeLabel({...indicator, change})}
          {rolling && " 24h"}{liveDay && " 1D"}
        </span>}
      {!isBitcoin && (current || indicator.as_of) && <span className="market-reading-date">{day && current ? formatDate(day.day) + " · " + barTime(current.date)
        : candle ? candleDate(candle) : observationDate(current?.date ?? indicator.as_of, isCape || !!margin)}
        {sessionTime && " · " + sessionTime}
        {volatility && (day || liveDay) && " · Delayed"}
        {isLatestBTC && " · In progress (UTC)"}</span>}
    </div>
    {isForwardPE && !archive?.length && <p className="chart-notice" role="status">
      {archive === null ? "Loading earlier readings…" : "Earlier readings unavailable. Showing daily estimates."}
    </p>}
    {archiveCount > 0 && <div className="forward-legend" role="group" aria-label="Forward P/E series">
      <span className="pe-archive" aria-current={onArchive}>12M consensus</span>
      <span aria-current={!onArchive}>Daily estimate</span>
    </div>}
    {debt && <MarginStats reading={debt} compare={!!compare}/>}
    {cta && <CtaDetails point={cta}/>}
    {candle && chart && <CandleDetails bar={candle} interval={chart.interval}/>}
    {overlays.enabled && !day && (!isBitcoin || chart) && points.length > 1 && <OverlayControls symbol={indicator.id}
      overlays={overlays} lines={lines} index={currentIndex} date={current?.date}
      onCycle={() => { overlays.toggle("cycle"); setHover(null); }}/>}
    {isBitcoin && !chart ? <p className="chart-notice" role="status">Bitcoin candles unavailable for this period.</p> :
      (points.length > 1 || !!day) && <>
      <div className="market-chart-layout" data-cycle={cycle || undefined}>
        <div className="market-plot" ref={plot}>
        {cycle && chart && <CycleGuide chart={chart} first={points[0].date} last={points[points.length - 1].date}/>}
        <svg viewBox="0 0 1000 145" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={indicator.label + " history. " + (compare ? "Yearly growth compared with SPY. " : chart ? chart.interval + " candlesticks. " : "") + "Use left and right arrow keys to explore observations."}
          onPointerMove={selectPointer} onPointerDown={selectPointer} onKeyDown={selectKey}
          onPointerCancel={() => setHover(null)}
          onPointerLeave={event => { if (event.pointerType !== "touch") setHover(null); }} onBlur={() => setHover(null)}>
          {isSentiment && <>
            <rect y={y(100)} width="1000" height={y(75) - y(100)} fill="var(--purchase)" opacity=".065"/>
            <rect y={y(25)} width="1000" height={y(0) - y(25)} fill="var(--sale)" opacity=".065"/>
          </>}
          {ticks.map(tick => <line key={tick} x1="0" x2="1000" y1={y(tick)} y2={y(tick)}
            className={isCta && tick === 0 ? "market-chart-grid cta-zero" : "market-chart-grid"}/>)}
          <g className="chart-series" key={[day ? "1D" : months, !!chart, !!compare, cycle, logScale].join("-")}>
            {chart ? <CandleMarks chart={chart} y={y}/> : <>
              {cta && <>
                <defs><linearGradient id={gradient} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="8" y2="133">
                  <stop offset=".5" stopColor="var(--purchase)"/>
                  <stop offset=".5" stopColor="var(--sale)"/>
                </linearGradient></defs>
                <path d={path + " L999," + y(0) + " L1," + y(0) + " Z"} opacity=".15" fill={"url(#" + gradient + ")"}/>
              </>}
              {!isCta && !isSentiment && !margin && !archivePath && <>
                <defs><linearGradient id={gradient} x1="0" x2="0" y1={isDrawdown ? 1 : 0} y2={isDrawdown ? 0 : 1}>
                  <stop stopColor="var(--chart-color)" stopOpacity=".4"/>
                  <stop offset=".65" stopColor="var(--chart-color)" stopOpacity=".12"/>
                  <stop offset="1" stopColor="var(--chart-color)" stopOpacity=".015"/>
                </linearGradient></defs>
                <path d={path + (isDrawdown ? " L999,8 L1,8 Z" : " L999,145 L1,145 Z")} fill={"url(#" + gradient + ")"} />
              </>}
              {spyPath && <path d={spyPath} className="market-chart-line margin-spy"/>}
              {archivePath && <path d={archivePath} className="market-chart-line pe-archive"/>}
              <path d={path} className="market-chart-line" style={cta ? {stroke: "url(#" + gradient + ")"} : undefined}/>
            </>}
            {overlays.enabled && !day && <AveragePaths lines={lines} chart={chart} points={points} x={x} y={y}/>}
          </g>
        </svg>
        <div className="market-cursor" ref={cursor} aria-hidden="true">
          {hover != null && current && <>
            <i className="market-crosshair" style={{left: cursorX}}/>
            <time dateTime={current.date} style={{left: `clamp(7.5ch, ${cursorX}, 100% - 7.5ch)`}}>
              {day ? barTime(current.date) : observationDate(current.date, isCape || !!margin)}
            </time>
          </>}
        </div>
        {!chart && crosshair != null && markerY != null && <i className={onArchive ? "market-point pe-archive" : "market-point"} aria-hidden="true" style={{left: (crosshair / 10) + "%", top: (markerY / 145 * 100) + "%"}}/>}
        {compare && debt?.spy != null && crosshair != null && <i className="market-point margin-spy" aria-hidden="true"
          style={{left: (crosshair / 10) + "%", top: (y(debt.spy) / 145 * 100) + "%"}}/>}
        </div>
        <div className="market-y-labels" aria-hidden="true">{ticks.map(tick =>
          <span key={tick} style={{top: (y(tick) / 145 * 100) + "%"}}>
            {margin && !compare ? debtAmount(tick) : isBitcoin && tick >= 1000 ? (tick / 1000) + "k" : tick.toFixed(indicator.unit === "percent" ? 2 : Number.isInteger(tick) ? 0 : 2)}{(isDrawdown || compare) && "%"}
          </span>)}</div>
      </div>
      <div className="market-x-labels" aria-hidden="true">{dates.map(({label, left}, i) =>
        <span key={left} hidden={coveredTick(left, label, i)} style={{left: left + "%"}}>{label}</span>
      )}</div>
    </>}
    {drawdown && <DrawdownDetails point={drawdown} live={isLatestBTC || !!sessionTime}/>}
    {current && isSentiment && <SentimentDetails history={all} current={current} crypto={isCryptoSentiment}/>}
    {!intradayOnly && !isDrawdown && current && (isCape || volatility) &&
      <HistoricalPercentiles indicator={indicator} current={current}/>}
    {isCta && <div className="market-history-foot cta-key">
      <span className="market-down">−100 Short</span><span>0 Neutral</span><span className="market-up">+100 Long</span>
    </div>}
    {!isCta && (!isBitcoinSeries || externalChart) && <div className="market-history-foot">
      {compare && spyPath && spy?.source_url && <a href={spy.source_url} target="_blank" rel="noreferrer">
        SPY · {spy.source}<ArrowUpRight size={13} aria-hidden="true"/>
      </a>}
      {session && (day || (session.candle && session.source !== indicator.source)) &&
        <a href={session.source === "Yahoo Finance" ? "https://finance.yahoo.com/" : "https://www.tiingo.com/"}
          target="_blank" rel="noreferrer">{session.source}<ArrowUpRight size={13} aria-hidden="true"/></a>}
      {!day && !isBitcoinSeries && <a href={indicator.source_url} target="_blank" rel="noreferrer"
        title={isForwardPE ? indicator.note ?? undefined : undefined}>
        {indicator.source}<ArrowUpRight size={13} aria-hidden="true"/>
      </a>}
      {isForwardPE && <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">
        Daily estimates · CC BY 4.0<ArrowUpRight size={13} aria-hidden="true"/>
      </a>}
      {externalChart && <a href={externalChart} target="_blank" rel="noreferrer" aria-label={`View ${indicator.label} on TradingView`}>TradingView<ArrowUpRight size={13} aria-hidden="true"/></a>}
    </div>}
  </section>;
}
