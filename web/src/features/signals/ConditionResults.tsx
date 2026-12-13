import { useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { formatDate, signedPct } from "../../lib/format";
import { horizons, usesVxo, type ConditionsResult, type Episode, type Horizon, type Metric, type Rule } from "./conditions";
import EpisodeChart from "./EpisodeChart";

const periods = {1:"1M", 6:"6M", 12:"1Y", 60:"5Y"};
const labels = {drawdown:"SPX drawdown", vix:"Volatility", cape:"CAPE"};
const colors = (n:number | null) => n ? (n > 0 ? "market-up" : "market-down") : "";
const count = (n:number) => n.toLocaleString("en-US");

function ReturnSummary({result, period}: {result:ConditionsResult; period:Horizon}) {
  const {episodes, matches, summary} = result;
  return <section className="panel hc-summary" aria-label="SPX forward returns">
    <div className="hc-head">
      <h2>Forward returns</h2>
      <div className="hc-counts">
        <strong>{count(episodes.length)}</strong> {episodes.length === 1 ? "episode" : "episodes"}
        <span>from {count(matches)} matching {matches === 1 ? "session" : "sessions"}</span>
      </div>
    </div>
    <table aria-label="SPX outcomes by holding period">
      <colgroup><col/>{horizons.map(h => <col key={h} className={h === period ? "hc-current" : undefined}/>)}</colgroup>
      <thead><tr><th scope="col">Holding period</th>
        {horizons.map(h => <th scope="col" key={h} aria-current={h === period}>{periods[h]}</th>)}
      </tr></thead>
      <tbody>
        <tr><th scope="row">Samples</th>{horizons.map(h => <td key={h}>{count(summary[h].count)}</td>)}</tr>
        <tr><th scope="row">Median return</th>{horizons.map(h =>
          <td className={colors(summary[h].median)} key={h}>{signedPct(summary[h].median)}</td>)}</tr>
        <tr><th scope="row">Positive returns</th>{horizons.map(h => {
          const n = summary[h].positivePct;
          return <td key={h}>{n == null ? "—" : <div className="hc-positive">
            <i aria-hidden="true"><i style={{width:n+"%"}}/></i>{n.toFixed(1)}%
          </div>}</td>;
        })}</tr>
        <tr><th scope="row">Worst return</th>{horizons.map(h =>
          <td key={h} className={colors(summary[h].worst)}>{signedPct(summary[h].worst)}</td>)}</tr>
        <tr><th scope="row">Median max drawdown</th>{horizons.map(h =>
          <td key={h}>{signedPct(summary[h].medianDrawdown)}</td>)}</tr>
        <tr><th scope="row">Worst drawdown</th>{horizons.map(h =>
          <td key={h} className={colors(summary[h].worstDrawdown)}>{signedPct(summary[h].worstDrawdown)}</td>)}</tr>
      </tbody>
    </table>
  </section>;
}

function reading(metric:Metric, value:number, date:string, compact = false) {
  if (metric === "vix") return (usesVxo(date) ? "VXO " : "VIX ") + value.toFixed(2);
  if (metric === "cape") return (compact ? "CAPE " : "") + value.toFixed(2) + "×";
  return (compact ? "SPX " : "") + signedPct(value);
}

const perPage = 8;

function Episodes({rows, rules, period, selected, select, excluded, missing}: {
  excluded:number; missing:number;
  rows:Episode[]; rules:Rule[]; period:Horizon; selected:number; select:(index:number, reveal?:boolean) => void;
}) {
  const lastPage = Math.ceil(rows.length / perPage) - 1;
  const current = Math.floor(selected / perPage);
  const offset = current * perPage;
  const peak = Math.max(.01, ...rows.map(e => Math.abs(e.forward[period]?.returnPct ?? 0)));
  return <section className="panel hc-episodes" aria-label="Matching episodes">
    <div className="hc-head">
      <h2>Episodes</h2>
      <div className="hc-statline">
        <span>{periods[period]} holding period</span>
        {!!excluded && <span>{count(excluded)} overlapping</span>}
        {!!missing && <span>{count(missing)} incomplete</span>}
      </div>
    </div>
    <div className="hc-scroll">
      <table aria-label="Episode returns and drawdowns">
        <thead><tr><th scope="col">First match</th>
          {rules.map(r => <th scope="col" className="hc-condition" key={r.metric}>{labels[r.metric]}</th>)}
          <th scope="col">{periods[period]} return</th><th scope="col">Max drawdown</th></tr></thead>
        <tbody>{rows.slice(offset,offset + perPage).map(({date,readings,forward}, i) => {
          const f = forward[period];
          const active = offset + i === selected;
          return <tr key={date} data-omitted={!f || !!f.excluded} data-active={active}
            onClick={() => select(offset + i, true)}>
            <th scope="row"><button type="button" aria-pressed={active}
              aria-label={"View " + formatDate(date) + " on SPX chart"}>{formatDate(date)}</button></th>
            {rules.map(r => <td key={r.metric} className="hc-condition">{reading(r.metric,readings[r.metric]!,date)}</td>)}
            {!f || f.excluded ? <td colSpan={2}>{!f ? "Incomplete" : "Overlap"}</td> : <>
              <td className={colors(f.returnPct)}>
                <div className="hc-return">
                  <i aria-hidden="true"><i style={{width:Math.abs(f.returnPct) / peak * 50 + "%"}}/></i>
                  {signedPct(f.returnPct)}
                </div>
              </td>
              <td>{signedPct(f.drawdown)}</td>
            </>}
            <td className="hc-compact-values">{rules.map(r => <span key={r.metric}>
              {reading(r.metric, readings[r.metric]!, date, true)}
            </span>)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
    {lastPage > 0 && <div className="hc-pager">
      <button type="button" onClick={() => select(offset - perPage)} disabled={!current}>
        <ChevronLeft size={15} aria-hidden="true"/>Newer
      </button>
      <span>{offset+1}–{Math.min(offset+perPage,rows.length)} of {count(rows.length)}</span>
      <button type="button" onClick={() => select(offset + perPage)} disabled={current === lastPage}>
        Older<ChevronRight size={15} aria-hidden="true"/>
      </button>
    </div>}
  </section>;
}

export default function ConditionResults({result,rules,archiveFailed}: {result:ConditionsResult; rules:Rule[]; archiveFailed?:boolean}) {
  const [period, setPeriod] = useState<Horizon>(12);
  const [showAll, setShowAll] = useState(false);
  const [date, setDate] = useState<string>();
  const chart = useRef<HTMLElement>(null);
  const {episodes, summary} = result;
  const {excluded, count:included} = summary[period];
  const missing = episodes.length - included - excluded;
  const all = showAll || !included;
  const canToggle = included > 0 && included < episodes.length;
  const rows = useMemo(() => episodes.filter(e => {
    const outcome = e.forward[period];
    return all || (outcome && !outcome.excluded);
  }).reverse(), [episodes, period, all]);
  // A date can move to another page or drop out when the horizon or rules change.
  const selected = Math.max(0, rows.findIndex(row => row.date === date));
  function select(index:number, reveal = false) {
    setDate(rows[index].date);
    if (reveal) chart.current?.scrollIntoView?.({block:"nearest"});
  }
  return <div className="hc-results">
    <section className="panel hc-history" aria-label="SPX historical matches" ref={chart}>
      <div className="hc-head">
        <h2>SPX <span>S&P 500</span></h2>
        <div className="hc-horizon">
          <span>Holding period</span>
          <div className="market-segment" role="group" aria-label="Holding period">
            {horizons.map(h => <button key={h} type="button" aria-pressed={h === period}
              onClick={() => setPeriod(h)}>{periods[h]}</button>)}
          </div>
        </div>
      </div>
      <EpisodeChart prices={result.prices} rows={rows} period={period} label={periods[period]}
        selected={selected} select={select}>
        {archiveFailed && <span role="status">VXO unavailable · VIX only</span>}
        <div className="hc-visibility">
          {(!showAll || !canToggle) && <span>{count(included)} included</span>}
          {canToggle && <button type="button" aria-pressed={showAll}
            onClick={() => {
              setDate(rows[selected].date);
              setShowAll(!showAll);
            }}>{showAll ? "Included only" : "Show all"}</button>}
        </div>
      </EpisodeChart>
    </section>
    <ReturnSummary result={result} period={period}/>
    <Episodes rows={rows} rules={rules} period={period} selected={selected} select={select}
      excluded={excluded} missing={missing}/>
  </div>;
}
