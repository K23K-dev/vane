import { useMemo, useState } from "react";
import { ChartSpline, ChevronLeft, ChevronRight } from "lucide-react";
import type { Result } from "../simulate";
import { formatDate, money, signedPct } from "../../../lib/format";
import BalancePlot from "../../../charts/BalancePlot";
import "./PortfolioChart.css";

const palette = ["var(--accent)", "var(--purchase)", "var(--comparison)"];

export function seriesColor(index: number) {
  return palette[index];
}

const views = ["Balance", "Cash", "Annual returns"] as const;
type View = typeof views[number];
type PlotView = Exclude<View, "Annual returns">;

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
  const lines = useMemo(() => result.series.map((s, i) => ({
    name: s.name, color: seriesColor(i), values: view === "Cash" ? s.cashBalances : s.balances,
  })), [result, view]);
  const last = result.dates.length - 1;
  const index = Math.min(selection ?? last, last);
  return <>
    <dl className="pc-legend" data-count={lines.length}>{lines.map(({ name, color, values }, i) => <div key={i}>
      <dt><i aria-hidden="true" style={{background: color}}/><span>{name}</span></dt>
      <dd>{money(values[index])}</dd>
    </div>)}</dl>
    <BalancePlot dates={result.dates} lines={lines} selection={selection} onSelect={setSelection}
      label={view === "Cash" ? "Cash balances" : "Portfolio balances"}/>
  </>;
}
