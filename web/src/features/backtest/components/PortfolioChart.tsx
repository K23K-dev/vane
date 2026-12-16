import { useId, useMemo, useState, type KeyboardEvent, type PointerEvent } from "react";
import { ChartSpline, ChevronLeft, ChevronRight } from "lucide-react";
import type { Result } from "../simulate";
import { formatDate, money, signedPct } from "../../../lib/format";
import "./PortfolioChart.css";

const palette = ["var(--accent)", "var(--purchase)", "var(--comparison)"];

export function seriesColor(index: number) {
  return palette[index];
}

function dateTicks(start: number, end: number) {
  const days = (end - start) / 86_400_000;
  const intervals = days < 4 ? 1 : 4;
  const detail: Intl.DateTimeFormatOptions = days < 180 ? { month: "short", day: "numeric" }
    : days < 4 * 366 ? { month: "short", year: "numeric" } : { year: "numeric" };
  const formatter = new Intl.DateTimeFormat("en-US", { ...detail, timeZone: "UTC" });
  return Array.from({ length: intervals + 1 }, (_, i) => ({
    text: formatter.format(start + (end - start) * i / intervals), left: 100 * i / intervals,
  }));
}

function scale(low: number, high: number, drawdown: boolean) {
  const span = high - low;
  const y = (value: number) => span ? 4 + 92 * (high - value) / span : 50;
  const target = Math.max(.01, span / 5);
  const unit = 10 ** Math.floor(Math.log10(target));
  const step = unit * ([1, 2, 2.5, 5, 10].find(n => n * unit >= target) ?? 10);
  const first = Math.ceil(low / step);
  const count = Math.floor(high / step) - first + 1;
  const ticks = count >= 2 ? Array.from({length: count}, (_, i) => (first + i) * step)
    : span >= .01 ? [low, high] : [high];

  const formatter = new Intl.NumberFormat("en-US", {
    notation: step >= 100 && high / step <= 100 ? "compact" : "standard", maximumFractionDigits: 2,
  });
  return { y, ticks: ticks.map(value => ({
    top: y(value), text: drawdown ? formatter.format(value || 0) + "%" : "$" + formatter.format(value),
  })) };
}

const views = ["Balance", "Drawdown", "Cash", "Annual returns"] as const;
type View = typeof views[number];
type PlotView = Exclude<View, "Annual returns">;

function plotData({ dates, series }: Result, view: PlotView) {
  const start = Date.parse(dates[0]);
  const end = Date.parse(dates[dates.length - 1]);
  const x = dates.map(day => 100 * (Date.parse(day) - start) / (end - start));
  const lines = series.map(s => {
    if (view === "Cash") return s.cashBalances;
    return view === "Drawdown" ? s.drawdowns : s.balances;
  });
  const min = Math.min(...lines.map(values => Math.min(...values)));
  const max = Math.max(...lines.map(values => Math.max(...values)));
  const { y, ticks } = scale(min, max, view === "Drawdown");
  const paths = lines.map(values => values.map((value, i) =>
    x[i].toFixed(3) + "," + y(value).toFixed(3)
  ).join(" "));
  return { x, y, lines, paths, ticks, labels: dateTicks(start, end) };
}

// The selected session always comes from the original data, including dates that share a pixel.
function nearest(x: number[], target: number) {
  let lo = 0;
  let hi = x.length - 1;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (x[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  return lo > 0 && target - x[lo - 1] < x[lo] - target ? lo - 1 : lo;
}

const pageSize = 12;

function AnnualReturns({series}: {series: Result["series"]}) {
  const [page, setPage] = useState(0);
  const years = series[0].annual;
  const start = Math.max(0, years.length - (page + 1) * pageSize);
  const end = years.length - page * pageSize;
  const visible = years.slice(start, end).reverse();

  return <div className="pc-annual">
    {years.length > pageSize && <div className="pc-pager">
      <button type="button" disabled={start === 0} onClick={() => setPage(page + 1)}>
        <ChevronLeft size={15} aria-hidden="true"/>Older
      </button>
      <span aria-live="polite">{years[start].year} – {years[end - 1].year}</span>
      <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>
        Newer<ChevronRight size={15} aria-hidden="true"/>
      </button>
    </div>}
    <table aria-label="Calendar year comparison">
      <thead><tr><th scope="col">Year</th>{series.map((s,i) => <th scope="col" key={i}>
        <i aria-hidden="true" style={{background: seriesColor(i)}}/>{s.name}
      </th>)}</tr></thead>
      <tbody>{visible.map(({year,partial},i) => <tr key={year}>
        <th scope="row">{year}{partial && <small>Partial</small>}</th>
        {series.map((s,j) => {
          const value = s.annual[end - 1 - i].value;
          const tone = value < 0 ? "var(--sale)" : value > 0 ? "var(--purchase)" : "var(--subtle)";
          const tint = 4 + Math.min(24, Math.abs(value) * .65);
          return <td key={j} style={{color: tone, backgroundColor: `color-mix(in srgb, currentColor ${tint}%, transparent)`}}>
            {signedPct(value)}
          </td>;
        })}
      </tr>)}</tbody>
    </table>
  </div>;
}

export default function PortfolioChart({ result }: { result: Result }) {
  const [selectedView, setView] = useState<View>("Balance");
  const [selection, setSelection] = useState<number | null>(null);
  const hasCash = useMemo(() => result.series.some(s => s.cashBalances.some(v => v > 0)), [result]);
  const view = selectedView === "Cash" && !hasCash ? "Balance" : selectedView;
  return <section className="pc-chart" aria-label="Portfolio growth" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setSelection(null);
  }}>
    <div className="pc-head">
      <h2><ChartSpline size={18} aria-hidden="true"/>Portfolio growth</h2>
      <div className="market-segment" role="group" aria-label="Chart view">
        {views.filter(name => name !== "Cash" || hasCash).map(name => <button key={name} type="button" aria-pressed={view === name}
          onClick={() => {
            if (name === "Annual returns") setSelection(null);
            setView(name);
          }}>{name}</button>)}
      </div>
    </div>
    {view === "Annual returns"
      ? <AnnualReturns key={result.dates[0] + result.dates.at(-1)} series={result.series}/>
      : <HistoryPlot result={result} view={view} selection={selection} setSelection={setSelection}/>}
    <footer className="pc-foot">
      <span>{formatDate(result.dates[0])} – {formatDate(result.dates.at(-1)!)}</span>
      <span>Total contributions <b>{money(result.invested)}</b></span>
    </footer>
  </section>;
}

function HistoryPlot({ result, view, selection, setSelection }: {
  result: Result; view: PlotView; selection: number | null; setSelection: (index: number | null) => void;
}) {
  const gradient = useId();
  const { dates, series } = result;
  const { x, y, lines, paths, ticks, labels } = useMemo(() => plotData(result, view), [result, view]);
  const drawdown = view === "Drawdown";
  const label = view === "Cash" ? "Cash balances" : drawdown ? "Portfolio drawdowns" : "Portfolio balances";
  const last = dates.length - 1;
  const index = Math.min(selection ?? last, last);
  const date = formatDate(dates[index]);
  const readings = lines.map(line => drawdown ? line[index].toFixed(2) + "%" : money(line[index]));

  function point(event: PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (width) setSelection(nearest(x, 100 * (event.clientX - left) / width));
  }

  function move(event: KeyboardEvent<HTMLDivElement>) {
    let next: number;
    switch (event.key) {
      case "Home": next = 0; break;
      case "End": next = last; break;
      case "ArrowLeft": case "ArrowDown": next = index - 1; break;
      case "ArrowRight": case "ArrowUp": next = index + 1; break;
      case "PageDown": next = index - 21; break;
      case "PageUp": next = index + 21; break;
      default: return;
    }
    event.preventDefault();
    setSelection(Math.max(0, Math.min(last, next)));
  }

  return <>
    <dl className="pc-legend" data-count={series.length}>{series.map(({ name }, i) => <div key={i}>
      <dt><i aria-hidden="true" style={{background: seriesColor(i)}}/><span>{name}</span></dt>
      <dd>{readings[i]}</dd>
    </div>)}</dl>
    <div className="pc-grid">
      <div className="pc-plot" role="slider" aria-label={label}
        tabIndex={0} aria-valuemin={0} aria-valuemax={last} aria-valuenow={index}
        aria-valuetext={[date, ...series.map(({ name }, i) => name + " " + readings[i])].join(", ")}
        onPointerDown={point} onPointerMove={point} onKeyDown={move}
        onPointerLeave={event => { if (event.pointerType !== "touch") setSelection(null); }}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id={gradient} x1="0" x2="0" y1={drawdown ? 1 : 0} y2={drawdown ? 0 : 1}>
              <stop offset="0%" stopColor={palette[0]} stopOpacity=".22"/>
              <stop offset="100%" stopColor={palette[0]} stopOpacity="0"/>
            </linearGradient>
          </defs>
          {ticks.map(({ top }) => <line key={top} x1="0" x2="100" y1={top} y2={top}/>)}
          <g key={view} className="chart-series">
            <polygon fill={`url(#${gradient})`} points={`0,${drawdown ? y(0) : 100} ${paths[0]} 100,${drawdown ? y(0) : 100}`}/>
            {paths.map((path, i) => <polyline key={i} points={path} stroke={seriesColor(i)}/>)}
          </g>
        </svg>
        {selection != null && <i className="pc-guide" style={{left: x[index] + "%"}}/>}
        {lines.map((line, i) => <i className="pc-point" key={i} style={{
          left: x[index] + "%", top: y(line[index]) + "%", color: seriesColor(i),
        }}/>)}
      </div>
      <div className="pc-prices" aria-hidden="true">{ticks.map(tick =>
        <span key={tick.top} style={{top: tick.top + "%"}}>{tick.text}</span>)}</div>
      <div className="pc-dates" aria-hidden="true">
        {labels.map(label => <span key={label.left} style={{left: label.left + "%"}}>{label.text}</span>)}
        {selection != null && <time dateTime={dates[index]}
          style={{left: `clamp(7ch, ${x[index]}%, 100% - 7ch)`}}>{date}</time>}
      </div>
    </div>
  </>;
}
