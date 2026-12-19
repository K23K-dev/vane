import { useEffect, useMemo, useState } from "react";
import { ChartSpline, Layers3, RotateCcw, SlidersHorizontal, Target } from "lucide-react";
import BalancePlot, { type BalanceLine } from "../../charts/BalancePlot";
import Dropdown from "../../components/Dropdown";
import { formatDate, money, signedPct, todayEastern } from "../../lib/format";
import { useTabCache } from "../../lib/tabCache";
import { issues, project, type Plan, type Point } from "./project";
import "./Projection.css";

const example: Plan = {
  initial: 10000, monthly: 500, increase: 0, years: 20,
  low: 4, base: 7, high: 10, inflation: 2.5, goal: 250000,
};
const cases = [
  {id: "low", name: "Lower", color: "var(--comparison)"},
  {id: "base", name: "Base", color: "var(--accent)"},
  {id: "high", name: "Higher", color: "var(--purchase)"},
] as const;
const monthLabel = new Intl.DateTimeFormat("en-US", {month: "short", year: "numeric", timeZone: "UTC"});
const shortAmount = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", notation: "compact",
  maximumFractionDigits: 2});

function amount(n: number) {
  return Math.abs(n) >= 1e6 ? shortAmount.format(n) : money(n, Math.abs(n) >= 1 || n === 0 ? 0 : 2);
}

function datesFrom(today: string, years: number) {
  const [year, month] = today.split("-").map(Number);
  return Array.from({length: years * 12 + 1}, (_, i) =>
    i === 0 ? today : new Date(Date.UTC(year, month + i, 0)).toISOString().slice(0, 10));
}

function Goal({points, dates, goal, real}: {points: Point[]; dates: string[]; goal: number; real: boolean}) {
  return <section className="panel pj-goal" aria-label="Time to goal">
    <div className="pj-head">
      <h2 title={money(goal)}><Target aria-hidden="true"/>Time to {amount(goal)}</h2>
      <span>{real ? "Today’s dollars" : "Nominal dollars"}</span>
    </div>
    <dl className="pj-columns">
      {cases.map(({id, color, name}) => {
        const hit = points.find(p => Math.round(p[id] * 100) >= Math.round(goal * 100));
        const years = Math.floor((hit?.month ?? 0) / 12), months = (hit?.month ?? 0) % 12;
        const shortfall = goal - points.at(-1)![id];
        return <div key={id}>
          <dt><i style={{background: color}}/>{name}</dt>
          <dd>{!hit ? "Not reached" : !hit.month ? "Today" : monthLabel.format(Date.parse(dates[hit.month]))}</dd>
          <span>{!hit ? amount(shortfall) + " short" : !hit.month ? "Goal met" :
            [years && years + "y", months && months + "mo"].filter(Boolean).join(" ")}</span>
        </div>;
      })}
    </dl>
  </section>;
}

function Growth({plan, real, onReal}: {plan: Plan; real: boolean; onReal: (next: boolean) => void}) {
  const [cursor, select] = useState<number | null>(null);
  const today = todayEastern();
  const dates = useMemo(() => datesFrom(today, plan.years), [today, plan.years]);
  const points = useMemo(() => project(plan, real), [plan, real]);
  const lines = useMemo<BalanceLine[]>(() => [
    ...[cases[1], cases[0], cases[2]].map(({id, name, color}) =>
      ({name, color, values: points.map(p => p[id])})),
    {name: "Contributions", color: "var(--muted)", values: points.map(p => p.contributed), dashed: true},
  ], [points]);
  const current = points[Math.min(cursor ?? points.length - 1, points.length - 1)];
  const gain = current.base - current.contributed;
  const date = current.month ? monthLabel.format(Date.parse(dates[current.month])) : "Today";

  return <div className="pj-results">
    <section className="panel pj-chart" aria-label="Portfolio growth">
      <div className="pj-head">
        <h2><ChartSpline aria-hidden="true"/>Portfolio growth</h2>
        <div className="market-segment" role="group" aria-label="Dollar basis">
          <button type="button" aria-pressed={!real} onClick={() => onReal(false)}>Nominal</button>
          <button type="button" aria-pressed={real} onClick={() => onReal(true)}>Today’s dollars</button>
        </div>
      </div>
      <dl className="pj-columns pj-values">
        {cases.map(({id, color, name}) => <div key={id}>
          <dt><i style={{background: color}}/>{name} · {plan[id]}%</dt>
          <dd style={{color}} title={money(current[id])}>{amount(current[id])}</dd>
        </div>)}
      </dl>
      <BalancePlot dates={dates} lines={lines} label="Projected balances" selection={cursor}
        onSelect={select} monthly band={[1, 2]}/>
      <div className="pj-breakdown">
        <span><i/>Contributed <b title={money(current.contributed)}>{amount(current.contributed)}</b></span>
        <span>Base growth <b title={money(gain)} style={{color: gain < 0 ? "var(--sale)" : "var(--purchase)"}}>
          {gain >= .005 ? "+" : ""}{amount(Math.abs(gain) < .005 ? 0 : gain)}</b></span>
        <time dateTime={dates[current.month]}>{date}</time>
      </div>
    </section>
    <Goal points={points} dates={dates} goal={plan.goal} real={real}/>
  </div>;
}

type Inputs = Record<keyof Plan, string>;
function inputsOf(plan: Plan) {
  return Object.fromEntries(Object.entries(plan).map(([key, n]) => [key, String(n)])) as Inputs;
}

export default function Projection() {
  const cache = useTabCache();
  const run = cache.backtest?.run;
  const [plan, setPlan] = useState(cache.projection?.plan ?? example);
  const [inputs, setInputs] = useState(() => inputsOf(plan));
  const [real, setReal] = useState(cache.projection?.real ?? false);
  const [source, setSource] = useState(cache.projection?.source ?? "");
  const [editing, setEditing] = useState(false);
  const [errors, setErrors] = useState<ReturnType<typeof issues>>({});
  const selected = run?.result.series.find(s => s.name === source &&
    Number(s.balances.at(-1)!.toFixed(2)) === Number(inputs.initial) && Number(run.draft.monthly) === Number(inputs.monthly));
  useEffect(() => { cache.projection = {plan, real, source: selected?.name ?? ""}; }, [cache, plan, real, selected]);

  function update(patch: Partial<Inputs>) {
    const next = {...inputs, ...patch};
    const candidate = Object.fromEntries(Object.entries(next).map(([key, s]) =>
      [key, s.trim() ? Number(s) : NaN])) as Plan;
    const invalid = issues(candidate);
    setInputs(next);
    setErrors(invalid);
    if (!Object.keys(invalid).length) setPlan(candidate);
  }

  function field(id: keyof Plan, name: string, unit: "$" | "%" | "years", color?: string) {
    const error = errors[id];
    return <label className="pj-field">
      <span>{color && <i style={{background: color}}/>}{name}</span>
      <span className="pj-control">
        {unit === "$" && <span aria-hidden="true">$</span>}
        <input type="number" step={unit === "years" ? 1 : "any"} inputMode="decimal"
          aria-label={name} value={inputs[id]} aria-invalid={!!error}
          aria-describedby={error ? "pj-error-" + id : undefined} onChange={event => {
            if (id === "initial" || id === "monthly") setSource("");
            update({[id]: event.target.value});
          }}/>
        {unit !== "$" && <span aria-hidden="true">{unit === "years" && inputs.years === "1" ? "year" : unit}</span>}
      </span>
      {error && <small id={"pj-error-" + id}>{error}</small>}
    </label>;
  }

  return <main className="pj">
    <header>
      <h1>Portfolio projection</h1>
      <button className="pj-edit" type="button" aria-expanded={editing} aria-controls="pj-plan"
        onClick={() => setEditing(!editing)}><SlidersHorizontal size={15} aria-hidden="true"/>{editing ? "Hide setup" : "Edit setup"}</button>
      <div className="market-range" role="group" aria-label="Projection period">
        {[5,10,20,30,40].map(n => <button type="button" key={n} aria-pressed={inputs.years === String(n)}
          onClick={() => update({years: String(n)})}>{n}Y</button>)}
      </div>
    </header>
    <div className="pj-layout" data-editing={editing}>
      <section className="panel pj-plan" aria-label="Projection setup" id="pj-plan">
        <div className="pj-group">
          <div className="pj-head">
            <h2><SlidersHorizontal aria-hidden="true"/>Setup</h2>
            <button type="button" className="pj-reset" onClick={() => {
              setPlan(example); setInputs(inputsOf(example)); setErrors({}); setReal(false); setSource("");
            }}><RotateCcw size={13} aria-hidden="true"/>Reset</button>
          </div>
          {run && <div className="pj-source">
            <Dropdown label="Start from" value={selected?.name ?? ""} options={[
              {label: "Custom balance", value: ""},
              ...run.result.series.map(s => ({label:s.name, value:s.name, detail:amount(s.balances.at(-1)!)})),
            ]} onChange={name => {
              const series = run.result.series.find(s => s.name === name);
              setSource(name);
              if (series) update({initial: series.balances.at(-1)!.toFixed(2), monthly: String(Number(run.draft.monthly))});
            }}/>
            {selected && <small>Backtest ending {formatDate(run.result.dates.at(-1)!)}
              {selected.cagr != null && " · " + signedPct(selected.cagr) + " CAGR"}</small>}
          </div>}
          <div className="pj-pair">
            {field("initial", "Starting balance", "$")}
            {field("monthly", "Monthly deposit", "$")}
            {field("increase", "Deposit increase / yr", "%")}
            {field("inflation", "Annual inflation", "%")}
          </div>
          <div className="pj-years">
            {field("years", "Time horizon", "years")}
            <input type="range" aria-label="Projection years" min={1} max={60} value={plan.years}
              onChange={e => update({years: e.target.value})}/>
          </div>
        </div>
        <div className="pj-group pj-rates">
          <h2><Layers3 aria-hidden="true"/>Annual returns</h2>
          {cases.map(({id, name, color}) => <div key={id}>{field(id, name + " case", "%", color)}</div>)}
        </div>
        <div className="pj-group pj-target">
          <h2><Target aria-hidden="true"/>Goal</h2>
          {field("goal", real ? "Target in today’s dollars" : "Target balance", "$")}
        </div>
        <p className="pj-note">Hypothetical returns compound monthly. Deposits are added at month-end. Taxes and fees are excluded.</p>
      </section>
      {Object.keys(errors).length > 0 && <p className="pj-error" role="alert">Showing the last valid projection.</p>}
      <p className="pj-summary">
        {amount(plan.initial)} start · {amount(plan.monthly)}/mo
        {plan.increase > 0 && " · +" + plan.increase + "%/yr"}
        {real && " · " + plan.inflation + "% inflation"}
      </p>
      <Growth key={plan.years} plan={plan} real={real} onReal={setReal}/>
    </div>
  </main>;
}
