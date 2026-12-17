import { memo, useMemo, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Eye, EyeOff, TrendingDown, TrendingUp } from "lucide-react";
import { priceTicks } from "../../charts/axes";
import { groupCandles } from "../../charts/candles";
import { candleDate, CandleDetails, CandleMarks, candleX } from "../../charts/MarketCandles";
import { money, signedPct } from "../../lib/format";
import { developing, outcome } from "./patterns";
import { trendLines } from "./trends";
import type { Bar, Pattern, Reversal, Trend } from "./types";

const color = (side: Trend["side"]) => side === "Support" ? "var(--comparison)" : "var(--accent)";

function displayCandles(visible: Bar[], closeup: boolean) {
  // Leave closeups and the first year daily. Allow room for three years
  // of calendar weeks or five years of months, including partial periods.
  const days = (Date.parse(visible.at(-1)!.date) - Date.parse(visible[0].date)) / 86_400_000;
  const limit = closeup || visible.length <= 252 ? visible.length : days <= 3 * 366 ? 180 : 64;
  const grouped = groupCandles(visible.map(b => ({...b, value: b.close})), limit);
  let next = 0;
  const bars = grouped.bars.map(bar => {
    let volume = 0;
    while (next < visible.length && visible[next].date <= bar.date) volume += visible[next++].volume;
    return {...bar, close: bar.value, volume};
  });
  return {bars, slots: grouped.slotDates.length, interval: grouped.interval};
}

function makePlot(bars: Bar[], sessions: number, pattern?: Pattern) {
  // Show enough context to inspect the setup and what happened after the decision.
  const start = Math.max(0, pattern ? pattern.start - 12 : bars.length - sessions);
  const end = pattern ? Math.min(bars.length - 1, pattern.end + 15) : bars.length - 1;
  const chart = displayCandles(bars.slice(start, end + 1), !!pattern);
  // Pattern geometry uses original session indexes. Trendlines use the visible wicks.
  const trends = pattern ? [] : trendLines(chart.bars, 0, chart.bars.length - 1);
  const lines = pattern && "rails" in pattern ? pattern.rails : trends;
  const values = [...chart.bars.flatMap(bar => [bar.low, bar.high]), ...lines.flatMap(l => [l.from, l.to])];
  if (pattern) values.push(pattern.trigger, pattern.invalidation);
  const high = Math.max(...values), low = Math.min(...values);
  const pad = Math.max((high - low) * (pattern && "turns" in pattern ? .14 : .09), high * .001);
  const x = (i: number) => pattern ? (i - start + .5) * 1000 / chart.slots : candleX(chart.bars[i], chart.slots);
  const y = (price: number) => 400 * (high + pad - price) / (high - low + 2 * pad);
  const ticks = priceTicks(low - pad, high + pad);
  const date = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", month: "short", ...(end - start >= 150 ? {year: "numeric"} : {day: "numeric"}),
  });
  const count = Math.min(chart.bars.length - 1, 6);
  const labels = Array.from({length: count + 1}, (_, i) => {
    const bar = chart.bars[Math.round(i * (chart.bars.length - 1) / count)];
    return { left: candleX(bar, chart.slots) / 10 + "%", label: date.format(Date.parse(i ? bar.date : bar.startDate)) };
  });
  return { chart, start, end, trends, ticks, labels, x, y, pattern };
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
          <span>{signedPct(100 * (line.to / close - 1))} · {line.touches} touches</span>
        </> : <span>No clear line</span>}</dd>
      </div>;
    })}
  </dl>;
}

type Props = {bars: Bar[]; ticker: string; sessions: number; pattern?: Pattern};

export default function TechnicalChart({bars, ticker, sessions, pattern}: Props) {
  const plot = useMemo(() => makePlot(bars, sessions, pattern), [bars, sessions, pattern]);
  const {chart, start, end, x, y, ticks, labels, trends} = plot;
  const [hover, setHover] = useState<number>();
  const [guide, setGuide] = useState<"trigger" | "invalidation">();
  const level = pattern && guide && pattern[guide];
  const triangle = pattern?.kind.endsWith("triangle");
  const guideColor = guide === "invalidation" ? (triangle ? "var(--comparison)" : "var(--sale)") : "var(--accent)";
  const last = chart.bars.length - 1;
  const index = hover ?? (pattern ? pattern.end - start : last);
  const bar = chart.bars[index];
  const previous = chart.bars[index - 1]?.close ?? bars[start - 1]?.close;
  const change = previous ? 100 * (bar.close / previous - 1) : null;
  const Move = change != null && change < 0 ? TrendingDown : TrendingUp;
  function point(event: PointerEvent<SVGSVGElement>) {
    const {left, width} = event.currentTarget.getBoundingClientRect();
    if (!width) return;
    const fraction = Math.max(0, Math.min(1, (event.clientX - left) / width));
    const slot = Math.min(chart.slots - 1, Math.floor(fraction * chart.slots));
    const index = chart.bars.findIndex(b => b.slot === slot);
    setHover(index < 0 ? undefined : index);
  }
  function key(event: KeyboardEvent<SVGSVGElement>) {
    if (event.key === "Escape") return setHover(undefined);
    const next = event.key === "Home" ? 0 : event.key === "End" ? last :
      event.key === "ArrowLeft" ? index - 1 : event.key === "ArrowRight" ? index + 1 : null;
    if (next === null) return;
    event.preventDefault();
    setHover(Math.min(last, Math.max(0, next)));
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
      <span>{date}</span>
    </div>
    <CandleDetails bar={bar} interval={chart.interval + " · adj."}/>
    <div className="market-chart-layout chart-series">
      <div className="market-plot">
        <svg viewBox="0 0 1000 400" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={ticker + " " + chart.interval.toLowerCase() + " candlesticks with " + (pattern ? pattern.kind : "trendlines") +
            ". Use the left and right arrows to explore prices."}
          onPointerMove={point} onPointerDown={point} onPointerCancel={() => setHover(undefined)}
          onPointerLeave={e => { if (e.pointerType !== "touch") setHover(undefined); }}
          onBlur={() => setHover(undefined)} onKeyDown={key}>
          <Marks plot={plot}/>
        </svg>
        {trends.map(line => line.anchors.map(i =>
          <i className="ta-touch" key={line.side + i} style={{left: x(i) / 10 + "%",
            top: y(line.side === "Support" ? chart.bars[i].low : chart.bars[i].high) / 4 + "%", color: color(line.side)}}/>))}
        {pattern && "turns" in pattern && <TurnLabels pattern={pattern} bars={bars} plot={plot}/>}
        {pattern && !developing(pattern) && <i className="ta-result" data-status={pattern.status}
          style={{left: x(pattern.end) / 10 + "%", top: y(bars[pattern.end].low) / 4 + "%"}}/>}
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
      <div><dt>{pattern.kind}</dt><dd>{outcome(pattern)}<span>{pattern.detail}</span></dd></div>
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
    </dl> : <Levels trends={trends} close={bars[end].close}/>}
  </>;
}
