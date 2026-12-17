import { useRef, useState } from "react";
import { Activity, BriefcaseBusiness, Landmark, RefreshCw } from "lucide-react";
import { LoadingChart, LoadingRows } from "../../components/Loading";
import Dropdown from "../../components/Dropdown";
import { formatDateTime } from "../../lib/format";
import MacroChart from "./MacroChart";
import { displayValue, metrics, observationMonth, period, useMacro, type Metric, type MacroSnapshot } from "./macroData";
import "./Macro.css";

const groups = [
  {title: "Inflation & jobs", icon: BriefcaseBusiness, ids: ["cpi", "core", "unemployment", "payrolls"]},
  {title: "Rates & liquidity", icon: Landmark, ids: ["fedfunds", "treasury10y", "treasury2y", "m2_growth", "m2"]},
  {title: "Growth & risk", icon: Activity, ids: ["gdp", "production", "sahm", "spread"]},
] as const;
const options = groups.flatMap(group => group.ids.map(id => ({value: id, label: metrics[id][0]})));

function Trend({data, id, month}: {data: MacroSnapshot; id: Metric; month: number}) {
  // Keep the 24-month timeline intact, even when an observation is missing.
  const history = data.series[id];
  const count = id === "gdp" ? 8 : 24;
  const values = Array.from({length: count}, (_, i) => history.get(month - (count - 1 - i) * (id === "gdp" ? 3 : 1)));
  const readings = values.filter(v => v !== undefined);
  if (readings.length < 2) return <span/>;
  const low = Math.min(...readings), high = Math.max(...readings);
  const path = values.map((v, i) => {
    if (v == null) return "";
    const x = 80 * i / (count - 1);
    const y = high === low ? 14 : 25 - 22 * (v - low) / (high - low);
    return (values[i - 1] == null ? "M" : "L") + x.toFixed(2) + "," + y.toFixed(2);
  }).join("");
  return <svg viewBox="0 0 80 28" preserveAspectRatio="none" aria-hidden="true">
    <path className="market-chart-line" d={path}/>
  </svg>;
}

function Readings({data, active, hover, choose}: {
  data: MacroSnapshot; active: Metric; hover: number | null; choose: (id: Metric) => void;
}) {
  return <section className="market-panel macro-readings" aria-label="Macro indicators">
    {groups.map(({title, icon: Icon, ids}) =>
      <div key={title}>
        <h2><Icon size={15} aria-hidden="true"/>{title}</h2>
        {ids.map(id => {
          const month = hover == null ? data.latest[id] : observationMonth(id, hover);
          const value = displayValue(id, data.series[id].get(month));
          const stamp = period(month, id === "gdp");
          return <button type="button" key={id} className="macro-item" aria-pressed={active === id}
            aria-label={metrics[id][0]} aria-description={stamp + ", " + value} onClick={() => choose(id)}>
            <span>{metrics[id][0]}</span>
            <Trend data={data} id={id} month={month}/>
            <span><strong>{value}</strong><small>{stamp}</small></span>
          </button>;
        })}
      </div>)}
  </section>;
}

export default function Macro() {
  const {data, loading, failed, refresh} = useMacro();
  const [years, setYears] = useState(10);
  const [hover, select] = useState<number | null>(null);
  const [id, setId] = useState<Metric>("cpi");
  const panel = useRef<HTMLElement>(null);
  function choose(metric: Metric) {
    select(null);
    setId(metric);
    const view = panel.current;
    if (view && view.getBoundingClientRect().top < parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)) {
      view.scrollIntoView({block: "start"});
    }
  }

  return <main className="market-shell macro">
    <header className="market-title-row">
      <h1>U.S. macro</h1>
      <button type="button" className="market-refresh" disabled={loading} onClick={refresh} aria-label="Refresh macro data">
        <RefreshCw size={15} aria-hidden="true"/><span>{loading ? "Updating…" : "Refresh"}</span>
      </button>
    </header>
    {failed && !loading && !data && <div className="panel view-failure">
      <p role="alert">U.S. macro data is unavailable. Refresh to try again.</p>
    </div>}
    {data && (failed || data.stale) && <p role="status" className="chart-notice">
      Refresh failed. Showing data retrieved {formatDateTime(data.asOf)}.
    </p>}
    {(data || loading) && <div className="macro-grid">
      <section ref={panel} className="market-panel macro-panel" aria-label="Macro trend">
        <header>
          <h2>{metrics[id][0]}</h2>
          <Dropdown label="Chart indicator" hideLabel value={id} options={options} onChange={choose}/>
          <div className="market-range" role="group" aria-label="Macro chart period">
            {[1, 5, 10, 20, 0].map(n => <button key={n} type="button" aria-pressed={years === n}
              onClick={() => {select(null); setYears(n);}}>{n ? n + "Y" : "All"}</button>)}
          </div>
        </header>
        {data ? <MacroChart data={data} id={id} years={years} hover={hover} select={select}/> :
          <LoadingChart label="Loading macro history…"/>}
      </section>
      {data ? <Readings data={data} active={id} hover={hover} choose={choose}/> :
        <div className="market-panel"><LoadingRows rows={13} label="Loading macro indicators…"/></div>}
    </div>}
    {data && <footer className="macro-notes">
      Sources via FRED
      <a href="https://fred.stlouisfed.org/series/CPIAUCNS" target="_blank" rel="noreferrer">BLS</a>
      <a href="https://fred.stlouisfed.org/series/GDPC1" target="_blank" rel="noreferrer">BEA</a>
      <a href="https://fred.stlouisfed.org/series/M2SL" target="_blank" rel="noreferrer">Federal Reserve</a>
      <a href="https://fred.stlouisfed.org/series/SAHMCURRENT" target="_blank" rel="noreferrer">Claudia Sahm</a>
      <a href="https://fred.stlouisfed.org/series/USREC" target="_blank" rel="noreferrer">St. Louis Fed · USREC</a>
    </footer>}
  </main>;
}
