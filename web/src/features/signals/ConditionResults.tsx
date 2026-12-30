import { useMemo, useState, type ReactNode } from "react";
import { ChartNoAxesColumn } from "lucide-react";
import { signedPct } from "../../lib/format";
import { horizons, type ConditionsResult } from "./conditions";
import EpisodeChart, { chartYears } from "./EpisodeChart";

const colors = (n:number | null) => n ? (n > 0 ? "market-up" : "market-down") : "";
const count = (n:number) => n.toLocaleString("en-US");

function ReturnSummary({summary}: Pick<ConditionsResult, "summary">) {
  return <section className="panel hc-summary" aria-label="SPX forward returns">
    <div className="hc-head">
      <h2><ChartNoAxesColumn size={18} aria-hidden="true"/>Forward returns</h2>
    </div>
    <table aria-label="SPX forward returns">
      <thead><tr><th scope="col">Metric</th>
        {horizons.map(h => <th scope="col" key={h}>{h}Y</th>)}
      </tr></thead>
      <tbody>
        <tr><th scope="row">Samples</th>{horizons.map(h => <td key={h}>{count(summary[h].count)}</td>)}</tr>
        <tr><th scope="row">Median total return</th>{horizons.map(h =>
          <td className={colors(summary[h].median)} key={h}>{signedPct(summary[h].median)}</td>)}</tr>
        <tr><th scope="row">Median CAGR</th>{horizons.map(h =>
          <td className={colors(summary[h].medianCagr)} key={h}>{signedPct(summary[h].medianCagr)}</td>)}</tr>
        <tr><th scope="row">Positive returns</th>{horizons.map(h => {
          const n = summary[h].positivePct;
          return <td key={h}>{n == null ? "—" : <div className="hc-positive">
            <i aria-hidden="true"><i style={{width:n+"%"}}/></i>{n.toFixed(1)}%
          </div>}</td>;
        })}</tr>
        <tr><th scope="row">Worst total return</th>{horizons.map(h =>
          <td key={h} className={colors(summary[h].worst)}>{signedPct(summary[h].worst)}</td>)}</tr>
        <tr><th scope="row">Median max drawdown</th>{horizons.map(h =>
          <td key={h}>{signedPct(summary[h].medianDrawdown)}</td>)}</tr>
        <tr><th scope="row">Worst drawdown</th>{horizons.map(h =>
          <td key={h} className={colors(summary[h].worstDrawdown)}>{signedPct(summary[h].worstDrawdown)}</td>)}</tr>
      </tbody>
    </table>
  </section>;
}

export default function ConditionResults({result,archiveNotice}: {result:ConditionsResult; archiveNotice?:ReactNode}) {
  const [showAll, setShowAll] = useState(false);
  const [date, setDate] = useState<string>();
  const {episodes, summary} = result;
  const included = summary[chartYears].count;
  const all = showAll || !included;
  const canToggle = included > 0 && included < episodes.length;
  const rows = useMemo(() => episodes.filter(e => {
    const outcome = e.forward[chartYears];
    return all || (outcome && !outcome.excluded);
  }).reverse(), [episodes, all]);
  // Keep the selected close when it still qualifies after a filter change.
  const selected = Math.max(0, rows.findIndex(row => row.date === date));
  return <div className="hc-results">
    <section className="panel hc-history" aria-label="SPX historical matches">
      <div className="hc-head">
        <h2>SPX <span>S&P 500</span></h2>
        <div className="hc-visibility">
          {(!showAll || !canToggle) && <span>{count(included)} included</span>}
          {canToggle && <button type="button" aria-pressed={showAll}
            onClick={() => {
              setDate(rows[selected].date);
              setShowAll(!showAll);
            }}>{showAll ? "Included only" : "Show all"}</button>}
        </div>
      </div>
      <EpisodeChart prices={result.prices} rows={rows} archiveNotice={archiveNotice}
        selected={selected} select={index => setDate(rows[index].date)}/>
    </section>
    <ReturnSummary summary={summary}/>
  </div>;
}
