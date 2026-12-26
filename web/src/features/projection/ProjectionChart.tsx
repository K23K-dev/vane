import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { ChartColumnStacked, Flag, Pin } from "lucide-react";
import { moveCursor } from "../../charts/interaction";
import PortfolioSummary, { type PortfolioMetric } from "../../charts/PortfolioSummary";
import { money } from "../../lib/format";
import { asPct, cash, prettyDate, sign, terse, tick } from "./format";
import type { ProjectionSession } from "./portfolio";
import type { Plan, Point } from "./project";

type Mode = ProjectionSession["mode"];
type Props = {
  plan: Plan;
  points: Point[];
  dates: string[];
  cagr: number;
  series: {symbol: string; color: string}[];
  hit: number | undefined;
  show: boolean;
  mode: Mode;
  setMode: (mode: Mode) => void;
};

function scaleFor(peak: number) {
  const max = Math.max(peak, 1);
  const target = max / 5;
  const base = 10 ** Math.floor(Math.log10(target));
  const unit = [1, 1.5, 2, 2.5, 3, 4, 5, 10].map(n => n * base).find(n => n >= target) ?? 10 * base;
  const ceiling = unit * Math.ceil(max / unit);
  const top = ceiling > max * 1.18 ? max * 1.065 : Math.max(max * 1.035, ceiling);
  const steps = Array.from({length: Math.floor(top / unit) + 1}, (_, i) => i * unit);
  return {steps, top};
}

// Anchor labels at the final bar, leaving room for a partial interval on the left.
function axisIndices(count: number, width: number, interval: number) {
  const room = Math.max(3, Math.floor(width / (interval === 3 ? 64 : 56)));
  const step = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20].find(n =>
    n >= count / room && (count % n === 0 || count % n >= n * .6)) ?? Math.ceil(count / room);
  return Array.from({length: Math.ceil(count / step)}, (_, i) => count - 1 - i * step).reverse();
}

type Selection = {month: number; pinned: boolean} | null;
type BarProps = Pick<Props, "plan" | "points" | "dates" | "series" | "hit" | "show"> & {
  split: boolean;
  selection: Selection;
  select: (value: Selection) => void;
  entry: Point;
  date: string;
};

function Bars({plan, points, dates, series, hit, show, split, selection, select, entry, date}: BarProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, measure] = useState(600);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width));
    observer.observe(ref.current!);
    return () => observer.disconnect();
  }, []);

  const {years, goal} = plan;
  const interval = years === 1 ? 1 : years <= 3 ? 3 : 12;
  const bars = points.filter(p => p.month > 0 && p.month % interval === 0);
  const count = bars.length;
  const peak = Math.max(...bars.map(p => split ? p.balance : Math.max(p.balance, p.contributed)));
  const {steps, top} = scaleFor(peak);
  const pct = (v: number) => 100 * v / top + "%";
  const position = (i: number) => 100 * (i + .5) / count;
  const spacing = width / count;
  const stemWidth = Math.min(52, spacing * (count > 31 ? .72 : count > 10 ? .76 : .69));

  const hitBar = hit == null ? -1 : Math.ceil(hit / interval) - 1;
  const mark = hitBar >= 0 && goal <= top && bars[hitBar]?.balance >= goal - .005;
  const above = goal > top || !peak;
  const leader = mark ? position(hitBar) : 100;
  const labelWidth = leader * width / 100;

  function axisText(i: number) {
    const iso = dates[bars[i].month];
    if (interval === 1) return prettyDate(iso).split(" ")[0];
    if (interval === 3) return prettyDate(iso).replace(/ 20/, " ’");
    return iso.slice(0, 4);
  }

  function tickStyle(i: number) {
    const shift = i === 0 && spacing < 30 ? 18 : i === count - 1 && spacing < 30 ? 82 : 50;
    return {left: position(i) + "%", transform: "translateX(-" + shift + "%)"};
  }

  function monthAt(event: MouseEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !Number.isFinite(event.clientX)) return entry.month;
    const index = Math.floor(count * (event.clientX - rect.left) / rect.width);
    return bars[Math.max(0, Math.min(count - 1, index))].month;
  }

  function move(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      select(event.key === "Escape" ? null : {month: entry.month, pinned: !selection?.pinned});
      return;
    }
    const month = moveCursor(event, entry.month, {max: years * 12, page: 12});
    if (month != null) select({month, pinned: !!selection?.pinned});
  }

  // The slider can visit every month even when the chart only plots year-end balances.
  const selected = selection && entry.month > 0 ? Math.ceil(entry.month / interval) - 1 : null;
  const reading = [date, "Balance " + money(entry.balance), "Contributions " + money(entry.contributed),
    "Growth " + money(entry.balance - entry.contributed)];
  if (split) series.forEach(({symbol}, i) => reading.push(tick(symbol) + " " + money(entry.balances[i])));

  return <div className="plot-pad">
    <div ref={ref} className="runway" tabIndex={0} role="slider" aria-label="Projected balances"
      aria-valuemin={0} aria-valuemax={years * 12} aria-valuenow={entry.month} aria-valuetext={reading.join(", ")}
      onKeyDown={move} onBlur={() => select(null)} onPointerCancel={() => select(null)}
      onPointerDown={e => {
        if (e.pointerType !== "mouse" && !selection?.pinned) select({month: monthAt(e), pinned: false});
      }}
      onPointerMove={e => {
        if (selection?.pinned && e.pointerType !== "touch") return;
        const month = monthAt(e);
        if (month !== selection?.month) select({month, pinned: false});
      }}
      onPointerLeave={e => { if (e.pointerType !== "touch" && !selection?.pinned) select(null); }}
      onClick={e => {
        const month = monthAt(e);
        select(selection?.pinned && month === selection.month ? null : {month, pinned: true});
      }}>
      {steps.map(v => <div key={v} className="guide" style={{bottom: pct(v)}}><span>{terse(v)}</span></div>)}
      <div className="bed" data-dense={split && series.length > 4} data-active={selected != null}>
        {bars.map((p, i) => <div key={p.month} className="column" data-current={selected === i}
          style={{width: 100 / count + "%"}}>
          <div className="stem" style={{width: stemWidth}}>
            {split ? series.map(({symbol, color}, j) =>
              <div key={symbol} data-segment={symbol} style={{height: pct(p.balances[j]), backgroundColor: color}}/>
            ) : <>
              <div className="principal" style={{height: pct(Math.min(p.balance, p.contributed))}}/>
              <div className={p.balance >= p.contributed ? "appreciation" : "decline"}
                style={{height: pct(Math.abs(p.balance - p.contributed))}}/>
            </>}
          </div>
        </div>)}
      </div>
      {show && <div className={"threshold" + (above ? " above" : "") + (labelWidth <= 105 ? " tight" : "")}
        style={{bottom: above ? "100%" : pct(goal), width: leader + "%"}}>
        <span><Flag size={13}/>{above && "↑ "}{terse(goal)} goal
          {mark && hit != null && labelWidth > 183 && <em>{prettyDate(dates[hit])}</em>}
        </span>
        {mark && <i/>}
      </div>}
      {axisIndices(count, width, interval).map(i => selected != null && Math.abs(selected - i) * spacing < 46
        ? null : <span className="year-mark" key={i} style={tickStyle(i)}>{axisText(i)}</span>)}
      {selected != null && <span className="year-mark highlight" style={tickStyle(selected)}>{axisText(selected)}</span>}
    </div>
  </div>;
}

export default function ProjectionChart({plan, points, dates, cagr, series, hit, show, mode, setMode}: Props) {
  const [selection, select] = useState<Selection>(null);
  useEffect(() => select(null), [plan.years, mode]);
  const split = mode === "ticker" && series.length > 1;
  const entry = points[selection?.month ?? points.length - 1] ?? points.at(-1)!;
  const date = entry.month ? prettyDate(dates[entry.month]) : "Today";
  const gain = entry.balance - entry.contributed;
  const earning = gain > -.005;
  const breakdown: PortfolioMetric[] = split
    ? series.map(({symbol, color}, i) => ({
      label: tick(symbol), marker: color, title: money(entry.balances[i]), value: cash(entry.balances[i]),
    }))
    : [
      {label: "Contributions", value: cash(entry.contributed), title: money(entry.contributed),
        marker: earning ? "var(--principal)" : undefined},
      {label: earning ? "Growth" : "Loss", value: sign(gain), title: money(gain),
        marker: earning ? "var(--purchase)" : "var(--sale)", tone: earning ? "profit" : "loss"},
    ];

  return <section className="panel chart-card" aria-label="Portfolio growth">
    <div className="pc-head">
      <div className="headline">
        <h2><ChartColumnStacked size={18} aria-hidden="true"/>Portfolio growth</h2>
        <time dateTime={dates[entry.month]}>{selection?.pinned && <Pin size={13}/>}{date}</time>
      </div>
      {series.length > 1 && <div className="market-segment" role="group" aria-label="Display">
        <button type="button" aria-pressed={!split} onClick={() => setMode("growth")} aria-label="Growth chart">
          Growth
        </button>
        <button type="button" aria-pressed={split} onClick={() => setMode("ticker")}
          aria-label="Show balances by ticker">By ticker</button>
      </div>}
    </div>
    <PortfolioSummary metrics={[
      {label: "Balance", value: cash(entry.balance), title: money(entry.balance),
        marker: !split && !earning ? "var(--principal)" : undefined},
      ...breakdown,
      {label: "CAGR", value: asPct(cagr), title: "Annualized portfolio growth before deposits and inflation"},
    ]}/>
    <Bars plan={plan} points={points} dates={dates} series={series} hit={hit} show={show}
      split={split} selection={selection} select={select} entry={entry} date={date}/>
  </section>;
}
