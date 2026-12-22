import { memo, useMemo, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Eye, EyeOff, TrendingDown, TrendingUp, ZoomIn, ZoomOut } from "lucide-react";
import { priceTicks } from "../../charts/axes";
import { moveCursor, pointerFraction } from "../../charts/interaction";
import { groupCandles } from "../../charts/candles";
import { candleDate, CandleDetails, CandleMarks, candleX } from "../../charts/MarketCandles";
import { formatDate, money, shortDate, shortMonth, signedPct } from "../../lib/format";
import { developing, outcome } from "./patterns";
import { CONTRACTION_RATIO } from "./quality";
import { trendLines } from "./trends";
import type { Bar, Interval, Pattern, Reversal, Trend } from "./types";

const color = (side: Trend["side"]) => side === "Support" ? "var(--comparison)" : "var(--accent)";

function displayCandles(visible: Bar[], interval: Interval) {
  if (interval === "Daily") {
    const bars = visible.map((b, slot) => ({...b, startDate: b.startDate ?? b.date, value: b.close, slot}));
    return {bars, slots: bars.length};
  }
  const grouped = groupCandles(visible.map(b => ({...b, value: b.close})), interval);
  const bars = grouped.bars.map(bar => ({...bar, close: bar.value}));
  return {bars, slots: grouped.slotDates.length};
}

function makePlot(prices: Bar[], scanBars: Bar[], visibleBars: number, interval: Interval, zoomed: boolean, pattern?: Pattern) {
  const from = Math.max(0, prices.length - visibleBars);
  const full = displayCandles(prices.slice(from), interval);
  // An edge week may be visible but absent from the completed candles used
  // by the scanner. Anchor the overlay by date to keep both views aligned.
  const offset = pattern ? pattern.start - full.bars.findIndex(b => b.date === scanBars[pattern.start].date) : 0;
  const left = pattern ? Math.max(0, pattern.start - offset - 12) : 0;
  const right = pattern ? Math.min(full.bars.length, pattern.end - offset + 16) : full.bars.length;
  const canZoom = left > 0 || right < full.bars.length;
  const start = offset + (zoomed ? left : 0);
  const previousClose = zoomed && left > 0 ? full.bars[left - 1].close : prices[from - 1]?.close;
  const chart = zoomed ? {
    bars: full.bars.slice(left, right).map((bar, slot) => ({...bar, slot})), slots: right - left,
  } : full;
  // Keep the overview's price scale stable when a pattern replaces the trendlines.
  const guides = zoomed ? [] : trendLines(chart.bars, 0, chart.bars.length - 1);
  const trends = pattern ? [] : guides;
  const lines = zoomed && pattern && "rails" in pattern ? pattern.rails : guides;
  const values = [...chart.bars.flatMap(bar => [bar.low, bar.high]), ...lines.flatMap(l => [l.from, l.to])];
  if (pattern && zoomed) values.push(pattern.trigger, pattern.invalidation);
  const high = Math.max(...values), low = Math.min(...values);
  const pad = Math.max((high - low) * (zoomed && pattern && "turns" in pattern ? .14 : .09), high * .001);
  const x = (i: number) => pattern ? (i - start + .5) * 1000 / chart.slots : candleX(chart.bars[i], chart.slots);
  const y = (price: number) => 400 * (high + pad - price) / (high - low + 2 * pad);
  const ticks = priceTicks(low - pad, high + pad);
  const date = interval !== "Daily" || chart.bars.length > 150 ? shortMonth : shortDate;
  const count = Math.min(chart.bars.length - 1, 6);
  const labels = Array.from({length: count + 1}, (_, i) => {
    const bar = chart.bars[Math.round(i * (chart.bars.length - 1) / Math.max(1, count))];
    return { left: candleX(bar, chart.slots) / 10 + "%", label: date.format(Date.parse(i ? bar.date : bar.startDate)) };
  });
  return { chart, start, previousClose, canZoom, trends, ticks, labels, x, y, pattern };
}

type Plot = ReturnType<typeof makePlot>;

function Outline({plot, pattern}: {plot: Plot; pattern: Pattern}) {
  const {x, y, chart, start} = plot;
  if ("neckline" in pattern) {
    const line = pattern.neckline;
    return <line className="ta-outline" x1={x(line.start)} x2={x(line.end)} y1={y(line.from)} y2={y(line.to)}/>;
  }
  if ("rails" in pattern) {
    // Pad flags to frame the first and last candle bodies. Converging
    // boundaries already run to the exact close used for the decision.
    const [upper, lower] = pattern.rails;
    const flag = pattern.kind === "Bear flag" || pattern.kind === "Bull flag";
    const pad = flag ? 3 : 0;
    const offset = flag ? .45 * (upper.to - upper.from) / (upper.end - upper.start) : 0;
    const left = x(upper.start - (flag ? .45 : 0)), right = x(upper.end + (flag ? .45 : 0));
    const a = left + "," + (y(upper.from - offset) - pad);
    const b = right + "," + (y(upper.to + offset) - pad);
    const c = right + "," + (y(lower.to + offset) + pad);
    const d = left + "," + (y(lower.from - offset) + pad);
    return <>
      <polygon points={[a,b,c,d].join(" ")} fill="var(--accent)" opacity=".09"/>
      <path className="ta-outline" d={"M" + a + "L" + b + "M" + d + "L" + c}/>
    </>;
  }

  // Find the lower convex envelope of the wicks. A smooth path through
  // those contacts follows an asymmetric bowl without cutting across it.
  const low = (i: number) => y(chart.bars[i - start].low) + 9;
  function bowl(first: number, last: number) {
    const edge: number[] = [];
    const slope = (a: number, b: number) => (low(b) - low(a)) / (b - a);
    for (let i = first; i <= last; i++) {
      while (edge.length > 1 && slope(edge.at(-2)!, edge.at(-1)!) <= slope(edge.at(-1)!, i)) edge.pop();
      edge.push(i);
    }
    const tangents = edge.map((i, n) => {
      if (i === first) return 1.5 * slope(first, edge[1]);
      if (i === last) return 1.5 * slope(edge[n - 1], last);
      const a = slope(edge[n - 1], i), b = slope(i, edge[n + 1]);
      return a * b <= 0 ? 0 : 2 * a * b / (a + b);
    });
    let path = `M${x(first)} ${low(first)}`;
    for (let n = 1; n < edge.length; n++) {
      const a = edge[n - 1], b = edge[n], step = (b - a) / 3;
      path += ` C${x(a + step)} ${low(a) + step * tangents[n - 1]} ${x(b - step)} ${low(b) - step * tangents[n]} ${x(b)} ${low(b)}`;
    }
    return path;
  }
  const last = developing(pattern) ? pattern.end : pattern.end - 1;
  return <path className="ta-outline" d={bowl(pattern.start, pattern.pivot) + bowl(pattern.pivot, last)}/>;
}

function TurnLabels({pattern, bars, plot}: {pattern: Reversal; bars: Bar[]; plot: Plot}) {
  const top = pattern.kind === "Double top" || pattern.kind === "Head and shoulders";
  const labels = pattern.turns.length === 3 ? ["1", "2"] : ["LS", "H", "RS"];
  return <>{labels.map((label, n) => {
    const i = pattern.turns[n * 2];
    return <span key={i} className="ta-turn" data-top={top} aria-hidden="true"
      style={{left: plot.x(i) / 10 + "%", top: plot.y(top ? bars[i].high : bars[i].low) / 4 + "%"}}>
      {label}
    </span>;
  })}</>;
}

const Marks = memo(function Marks({plot}: {plot: Plot}) {
  const {x, y, chart, ticks, trends, pattern} = plot;
  return <>
    {ticks.map(t => <line key={t} x1="0" x2="1000" y1={y(t)} y2={y(t)} className="market-chart-grid"/>)}
    {pattern && <Outline plot={plot} pattern={pattern}/>}
    <CandleMarks chart={chart} y={y}/>
    {pattern && <g fill="var(--surface)" opacity=".48">
      <rect x="0" y="0" width={x(pattern.start - .5)} height="400"/>
      <rect x={x(pattern.end + .5)} y="0" width={Math.max(0, 1000 - x(pattern.end + .5))} height="400"/>
    </g>}
    {trends.map(line => {
      const last = line.anchors.at(-1)!;
      const at = (index: number) => line.from + (line.to - line.from) * (index - line.start) / (line.end - line.start);
      return <g key={line.side} stroke={color(line.side)} className="ta-line">
        <line x1={x(line.start)} x2={x(last)} y1={y(line.from)} y2={y(at(last))}/>
        <line x1={x(last)} x2={x(line.end)} y1={y(at(last))} y2={y(line.to)} strokeDasharray="5 4"/>
      </g>;
    })}
  </>;
});

function Levels({trends, close}: {trends: Trend[]; close: number}) {
  return <dl className="ta-levels">
    {(["Support", "Resistance"] as const).map(side => {
      const line = trends.find(l => l.side === side);
      return <div key={side}>
        <dt><i style={{background: color(side)}}/>{side}</dt>
        <dd>{line ? <>{money(line.to)}
          <span>{signedPct(100 * (line.to / close - 1))} · {line.anchors.length} touches</span>
        </> : <span>No clear line</span>}</dd>
      </div>;
    })}
  </dl>;
}

function multiple(value: number | undefined, unit = "×") {
  if (value == null) return "—";
  return (value > 0 && value < .005 ? "<0.01" : value.toFixed(2)) + unit;
}

const units = {Daily: "days", Weekly: "weeks"};

function SetupQuality({pattern, bars, interval}: {pattern: Pattern; bars: Bar[]; interval: Interval}) {
  if (!pattern.quality) return null;
  const {grade, fit, relativeVolume, contraction, strength, aligned, followUp} = pattern.quality;
  const touches = "railTouches" in pattern ? pattern.railTouches : undefined;
  const followDate = followUp?.index == null ? undefined : bars[followUp.index].date;
  return <div className="ta-quality" role="group" aria-label="Setup quality">
    <div className="ta-assessment">
      {pattern.status === "Breakout" && <strong data-grade={grade}
        title="A strong break has a clear fit, at least 1.5× normal volume and a close at least 0.25 ATR past the level. The grade describes conditions at the close.">
        {grade} breakout
      </strong>}
      {pattern.status === "Forming" && grade === "Strong" && <strong>Trend aligned · Volume contracted</strong>}
      <span>{fit} fit{touches && ` · ${touches[0]} upper, ${touches[1]} lower touches`}</span>
      {followUp && <span className="ta-follow">
        Follow-through <b data-follow={followUp.label}>{followUp.label === "Held 5 days" ? "Held 5 " + units[interval] : followUp.label}</b>
        {followDate && <time dateTime={followDate}>{formatDate(followDate)}</time>}
      </span>}
    </div>
    <dl>
      <div title="Average daily volume in this bar relative to the prior 20 bars’ median">
        <dt>Volume vs 20{interval[0]}</dt>
        <dd>{multiple(relativeVolume)}</dd>
      </div>
      <div title="Median volume near the end of the setup relative to the preceding 20 bars">
        <dt>Setup volume</dt>
        <dd>{multiple(contraction)}
          {contraction != null && contraction < CONTRACTION_RATIO && <span>Contracted</span>}
        </dd>
      </div>
      <div title="Direction of the setup relative to the prior 50-bar moving average">
        <dt>50{interval[0]} trend</dt>
        <dd>{aligned == null ? "—" : aligned ? "Aligned" : "Opposed"}</dd>
      </div>
      {pattern.status === "Breakout" && <div title="Distance past the broken level in units of the prior 14 bars’ average true range">
        <dt>Break distance</dt>
        <dd>{multiple(strength, " ATR")}</dd>
      </div>}
    </dl>
  </div>;
}

type Props = {bars: Bar[]; scanBars?: Bar[]; ticker: string; visibleBars: number; interval: Interval; pattern?: Pattern};

export default function TechnicalChart({bars, scanBars = bars, ticker, visibleBars, interval, pattern}: Props) {
  const [zoomed, setZoomed] = useState(false);
  const plot = useMemo(() => makePlot(bars, scanBars, visibleBars, interval, zoomed, pattern),
    [bars, scanBars, visibleBars, interval, zoomed, pattern]);
  const {chart, start, previousClose, canZoom, x, y, ticks, labels, trends} = plot;
  const [hover, setHover] = useState<number>();
  const [guide, setGuide] = useState<"trigger" | "invalidation">();
  const level = pattern && guide && pattern[guide];
  const triangle = pattern?.kind.endsWith("triangle");
  const guideColor = guide === "invalidation" ? (triangle ? "var(--comparison)" : "var(--sale)") : "var(--accent)";
  const last = chart.bars.length - 1;
  const index = hover ?? (pattern ? pattern.end - start : last);
  const bar = chart.bars[index];
  const previous = chart.bars[index - 1]?.close ?? previousClose;
  const change = previous ? 100 * (bar.close / previous - 1) : null;
  const Move = change != null && change < 0 ? TrendingDown : TrendingUp;
  function point(event: PointerEvent<SVGSVGElement>) {
    const fraction = pointerFraction(event);
    if (fraction == null) return;
    const slot = Math.min(chart.slots - 1, Math.floor(fraction * chart.slots));
    const index = chart.bars.findIndex(b => b.slot === slot);
    setHover(index < 0 ? undefined : index);
  }
  function key(event: KeyboardEvent<SVGSVGElement>) {
    if (event.key === "Escape") return setHover(undefined);
    const next = moveCursor(event, index, { max: last });
    if (next != null) setHover(next);
  }
  const cursor = candleX(bar, chart.slots) / 10 + "%";
  const date = candleDate(bar);
  const inset = Math.max(7.5, date.length / 2 + 1) + "ch";
  return <>
    <div className="market-reading">
      <strong>{money(bar.value)}</strong>
      {change != null && <span className={change < 0 ? "market-down" : "market-up"}>
        <Move aria-hidden="true"/>{signedPct(change)}
      </span>}
      <span className="ta-date">{date}</span>
      {canZoom && <button type="button" className="ta-return ta-zoom"
        onClick={() => { setHover(undefined); setZoomed(!zoomed); }}>
        {zoomed ? <ZoomOut aria-hidden="true"/> : <ZoomIn aria-hidden="true"/>}
        {zoomed ? "Full range" : "Zoom to setup"}
      </button>}
    </div>
    <CandleDetails bar={bar} interval={interval + " · adj."}/>
    <div className="market-chart-layout chart-series">
      <div className="market-plot">
        <svg viewBox="0 0 1000 400" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={ticker + " " + interval.toLowerCase() + " candlesticks with " + (pattern ? pattern.kind : "trendlines") +
            ". Use the left and right arrows to explore prices."}
          onPointerMove={point} onPointerDown={point} onPointerCancel={() => setHover(undefined)}
          onPointerLeave={e => { if (e.pointerType !== "touch") setHover(undefined); }}
          onBlur={() => setHover(undefined)} onKeyDown={key}>
          <Marks plot={plot}/>
        </svg>
        {trends.map(line => line.anchors.map(i =>
          <i className="ta-touch" key={line.side + i} style={{left: x(i) / 10 + "%",
            top: y(line.side === "Support" ? chart.bars[i].low : chart.bars[i].high) / 4 + "%", color: color(line.side)}}/>))}
        {pattern && "turns" in pattern && <TurnLabels pattern={pattern} bars={scanBars} plot={plot}/>}
        {pattern && !developing(pattern) && <i className="ta-result" data-status={pattern.status}
          style={{left: x(pattern.end) / 10 + "%", top: y(scanBars[pattern.end].low) / 4 + "%"}}/>}
        {level != null && <i className="ta-guide" style={{top: y(level) / 4 + "%", color: guideColor}}/>}
        {hover != null && <div className="market-cursor" aria-hidden="true">
          <i className="market-crosshair" style={{left: cursor}}/>
          <time style={{left: `clamp(${inset}, ${cursor}, 100% - ${inset})`}}>{date}</time>
        </div>}
      </div>
      <div className="market-y-labels" aria-hidden="true">
        {ticks.map(t => <span key={t} style={{top: y(t) / 4 + "%"}}>{Number(t.toFixed(2))}</span>)}
        {level != null && <span className="ta-price-tag" style={{top: y(level) / 4 + "%", color: guideColor}}>{level.toFixed(2)}</span>}
      </div>
    </div>
    <div className="market-x-labels" aria-hidden="true" style={{visibility: hover == null ? "visible" : "hidden"}}>
      {labels.map(({left, label}) => <span style={{left}} key={left}>{label}</span>)}
    </div>
    {pattern ? <dl className="ta-levels ta-decision">
      <div><dt>{pattern.kind}</dt><dd>{outcome(pattern)}<span>{pattern.detail.replace(/sessions|days/, units[interval])}</span></dd></div>
      {(["trigger", "invalidation"] as const).map(name => {
        const label = triangle ? (name === "trigger" ? "Upper boundary" : "Lower boundary")
          : name === "invalidation" ? "Invalidation" : "neckline" in pattern ? "Neckline" : "Breakout level";
        const above = (name === "trigger") === (pattern.trigger > pattern.invalidation);
        const Icon = guide === name ? Eye : EyeOff;
        return <div key={name}>
          <dt><button type="button" aria-pressed={guide === name} style={{color: guide === name ? guideColor : undefined}}
            onClick={() => setGuide(guide === name ? undefined : name)}
            title={guide === name ? "Hide price level" : "Show price level"}>
            {label}<Icon size={14} aria-hidden="true"/>
          </button></dt>
          <dd>{money(pattern[name])}<span>Close {above ? "above" : "below"}</span></dd>
        </div>;
      })}
    </dl> : <Levels trends={trends} close={bars.at(-1)!.close}/>}
    {pattern && <SetupQuality pattern={pattern} bars={scanBars} interval={interval}/>}
  </>;
}
