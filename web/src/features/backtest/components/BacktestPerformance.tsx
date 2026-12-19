import { useLayoutEffect, useRef, useState } from "react";
import { Table2 } from "lucide-react";
import type { Result, Series } from "../simulate";
import { compactDollars, money, signedPct } from "../../../lib/format";
import { useSharpe } from "../useBacktest";
import { seriesColor } from "./PortfolioChart";
import "./BacktestPerformance.css";

function color(value: number) {
  return value > 0 ? "positive" : value < 0 ? "negative" : undefined;
}

const metrics = [
  {label: "End balance", render: (s: Series, _sharpe?: number | null, compact = false) => {
    const balance = s.balances.at(-1)!;
    return compact && balance >= 1e8
      ? <strong title={money(balance)}>{compactDollars.format(balance)}</strong>
      : <strong>{money(balance)}</strong>;
  }},
  {label: "Total return", render: (s: Series) => <span className={color(s.totalReturn)}>{signedPct(s.totalReturn)}</span>},
  {label: "CAGR", render: (s: Series) => signedPct(s.cagr)},
  {label: "Max drawdown", render: (s: Series) => <span className={color(s.maxDrawdown)}>{signedPct(s.maxDrawdown)}</span>},
  {label: "Recovery time", render: (s: Series) => s.recoveryDays == null
    ? "Unrecovered" : s.recoveryDays + (s.recoveryDays === 1 ? " day" : " days")},
  {label: "Sharpe ratio", render: (_s: Series, sharpe?: number | null) => sharpe === undefined ? "…" : sharpe?.toFixed(2) ?? "—"},
];

export default function BacktestPerformance({result}: {result: Result}) {
  const {series} = result;
  const ratios = useSharpe(result);
  const panel = useRef<HTMLElement>(null);
  const [compact, setCompact] = useState(false);
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setCompact(entry.contentRect.width < 760));
    observer.observe(panel.current!);
    return () => observer.disconnect();
  }, []);

  function name(s: Series, index: number) {
    return <span className="bt-series">
      <i className="bt-dot" aria-hidden="true" style={{background:seriesColor(index)}}/>
      <span>{s.name}</span>
    </span>;
  }
  const seriesHeaders = series.map((s, i) => <th key={i} scope="col">{name(s, i)}</th>);
  return <section className="panel bt-stats" ref={panel} aria-label="Performance">
    <h2><Table2 size={17} aria-hidden="true"/>Performance</h2>
    <div className="bt-scroll">
      <table aria-label="Portfolio comparison" className={compact ? "bt-transposed" : undefined} data-count={series.length}>
        {compact ? <>
          <thead><tr><th scope="col">Metric</th>{seriesHeaders}</tr></thead>
          <tbody>{metrics.map(metric => <tr key={metric.label}>
            <th scope="row">{metric.label}</th>
            {series.map((s, i) => <td key={i}>{metric.render(s, ratios?.[i], true)}</td>)}
          </tr>)}</tbody>
        </> : <>
          <thead><tr><th scope="col">Portfolio</th>{metrics.map(m => <th key={m.label} scope="col">{m.label}</th>)}</tr></thead>
          <tbody>{series.map((s,i) => <tr key={i}>
            <th scope="row">{name(s,i)}</th>
            {metrics.map(m => <td key={m.label}>{m.render(s, ratios?.[i])}</td>)}
          </tr>)}</tbody>
        </>}
      </table>
    </div>
  </section>;
}
