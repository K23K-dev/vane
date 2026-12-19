import { useId, useMemo, type KeyboardEvent, type PointerEvent } from "react";
import { formatDate, money } from "../lib/format";
import { nearest } from "./axes";
import "./BalancePlot.css";

export type BalanceLine = { name: string; color: string; values: number[]; dashed?: boolean };

type Props = {
  dates: string[];
  lines: BalanceLine[];
  label: string;
  selection: number | null;
  onSelect: (index: number | null) => void;
  monthly?: boolean;
  band?: [number, number];
};

const month = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", year: "numeric" });

function monthTicks(dates: string[]) {
  const last = dates.length - 1;
  const intervals = last % 48 === 0 || last < 48 ? 4 : 5;
  return Array.from({ length: intervals + 1 }, (_, i) => {
    const index = Math.round(i * last / intervals);
    const text = last < 48 ? month.format(Date.parse(dates[index])) : dates[index].slice(0, 4);
    return {text: i ? text : "Now", left: 100 * index / last};
  });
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

function scale(low: number, high: number) {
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
    top: y(value), text: "$" + formatter.format(value),
  })) };
}

function plotData(dates: string[], lines: BalanceLine[], monthly: boolean, low?: number, high?: number) {
  const start = Date.parse(dates[0]);
  const end = Date.parse(dates.at(-1)!);
  const x = dates.map((day, i) => monthly
    ? 100 * i / (dates.length - 1)
    : 100 * (Date.parse(day) - start) / (end - start));
  const min = Math.min(...lines.map(line => Math.min(...line.values)));
  const max = Math.max(...lines.map(line => Math.max(...line.values)));
  const { y, ticks } = scale(min, max);
  const points = lines.map(line => line.values.map((value, i) =>
    x[i].toFixed(3) + "," + y(value).toFixed(3)
  ));
  const paths = points.map(row => row.join(" "));
  // Trace one scenario forward and the other backward to close the gap between them.
  const fill = low != null && high != null
    ? paths[low] + " " + points[high].reverse().join(" ")
    : "0,100 " + paths[0] + " 100,100";
  const order = lines.map((_, i) => i);
  if (monthly) order.reverse(); // Keep the base case visible when two assumptions coincide.
  return { x, y, paths, ticks, fill, order, labels: monthly ? monthTicks(dates) : dateTicks(start, end) };
}

export default function BalancePlot({dates, lines, label, selection, onSelect, monthly = false, band}: Props) {
  const gradient = useId();
  const [low, high] = band ?? [];
  const plot = useMemo(() => dates.length > 1 && lines.length
    ? plotData(dates, lines, monthly, low, high) : null, [dates, lines, monthly, low, high]);
  if (!plot) return null;
  const { x, y, paths, ticks, fill, order, labels } = plot;
  const last = dates.length - 1;
  const index = Math.min(selection ?? last, last);
  const date = monthly ? month.format(Date.parse(dates[index])) : formatDate(dates[index]);
  const page = monthly ? 12 : 21;

  function point(event: PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (width) onSelect(nearest(x, 100 * (event.clientX - left) / width));
  }

  function move(event: KeyboardEvent<HTMLDivElement>) {
    let next: number;
    switch (event.key) {
      case "Home": next = 0; break;
      case "End": next = last; break;
      case "ArrowLeft": case "ArrowDown": next = index - 1; break;
      case "ArrowRight": case "ArrowUp": next = index + 1; break;
      case "PageDown": next = index - page; break;
      case "PageUp": next = index + page; break;
      default: return;
    }
    event.preventDefault();
    onSelect(Math.max(0, Math.min(last, next)));
  }

  return <div className="pc-grid" data-monthly={monthly || undefined}>
    <div className="pc-plot" role="slider" aria-label={label}
      tabIndex={0} aria-valuemin={0} aria-valuemax={last} aria-valuenow={index}
      aria-valuetext={[date, ...lines.map(line => line.name + " " + money(line.values[index]))].join(", ")}
      onPointerDown={point} onPointerMove={point} onKeyDown={move}
      onBlur={monthly ? () => onSelect(null) : undefined}
      onPointerCancel={() => onSelect(null)}
      onPointerLeave={event => { if (event.pointerType !== "touch") onSelect(null); }}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor={lines[high ?? 0].color} stopOpacity={band ? ".15" : ".22"}/>
            <stop offset="100%" stopColor={lines[low ?? 0].color} stopOpacity={band ? ".055" : "0"}/>
          </linearGradient>
        </defs>
        {ticks.map(({ top }) => <line key={top} x1="0" x2="100" y1={top} y2={top}/>)}
        <g key={label} className="chart-series">
          <polygon fill={`url(#${gradient})`} points={fill}/>
          {order.map(i => <polyline key={i} points={paths[i]} stroke={lines[i].color}
            strokeDasharray={lines[i].dashed ? "5 5" : undefined}/>)}
        </g>
      </svg>
      {selection != null && <i className="pc-guide" style={{left: x[index] + "%"}}/>}
      {order.map(i => <i className="pc-point" key={i} style={{
        left: x[index] + "%", top: y(lines[i].values[index]) + "%", color: lines[i].color,
      }}/>)}
    </div>
    <div className="pc-prices" aria-hidden="true">{ticks.map(tick =>
      <span key={tick.top} style={{top: tick.top + "%"}}>{tick.text}</span>)}</div>
    <div className="pc-dates" aria-hidden="true">
      {labels.map(label => <span key={label.left} style={{left: label.left + "%"}}>{label.text}</span>)}
      {selection != null && <time dateTime={dates[index]}
        style={{left: `clamp(7ch, ${x[index]}%, 100% - 7ch)`}}>{date}</time>}
    </div>
  </div>;
}
