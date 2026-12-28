import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { RotateCcw, SlidersHorizontal, Target } from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { formatDate, money, signedPct, todayEastern } from "../../lib/format";
import { useTabCache } from "../../lib/tabCache";
import { cash, datesFrom, prettyDate, sign } from "./format";
import Holdings from "./Holdings";
import { example, planOf, resolveRates, type ProjectionSession } from "./portfolio";
import { forecast, firstHit, issues, MAX_YEARS, type Plan } from "./project";
import ProjectionChart from "./ProjectionChart";
import { useReturns } from "./useReturns";
import "./Projection.css";

type Editor = {
  session: ProjectionSession;
  errors: ReturnType<typeof issues>;
  update: (changes: Partial<ProjectionSession>) => void;
};

function Field({editor, id, label, unit, inline}: {
  editor: Editor; id: keyof Plan; label: string; unit: "$" | "%" | "years"; inline?: boolean;
}) {
  const {session: {inputs}, errors, update} = editor;
  const value = inputs[id], error = errors[id];
  const dollar = unit === "$";
  const formatted = value ? Number(value).toLocaleString("en-US", {maximumFractionDigits: 10}) : "";
  return <label className={"v-field" + (inline ? " v-inline" : "")}>
    <span className="v-field-label">{label}</span>
    <span className={"v-field-control" + (error ? " invalid" : "")}>
      {dollar && <span aria-hidden="true">$</span>}
      <input type="number" className={dollar ? "v-money" : undefined}
        step={id === "years" ? 1 : "any"} min={id === "years" || id === "goal" ? 1 : 0}
        max={id === "years" ? MAX_YEARS : undefined} inputMode={id === "years" ? "numeric" : "decimal"}
        aria-label={label} value={value} aria-invalid={!!error} aria-describedby={error ? "pj-error-" + id : undefined}
        onFocus={e => e.currentTarget.select()} onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
        onChange={e => update({
          inputs: {...inputs, [id]: e.target.value},
          ...(id === "initial" || id === "monthly" ? {source: ""} : {}),
        })}/>
      {dollar ? <span className="mask-amt" aria-hidden="true">{formatted}</span> :
        <span aria-hidden="true">{unit === "years" && value === "1" ? "year" : unit}</span>}
    </span>
    {error && <small id={"pj-error-" + id}>{error}</small>}
  </label>;
}

function Settings({editor, reset}: {editor: Editor; reset: () => void}) {
  const {session, update, errors} = editor;
  const {inputs, rebalance, rows} = session;
  const run = useTabCache().backtest?.run;
  const selected = run?.result.series.find(series => series.name === session.source &&
    Number(series.balances.at(-1)!.toFixed(2)) === Number(inputs.initial) &&
    Number(run.draft.monthly) === Number(inputs.monthly));
  const years = errors.years ? 1 : Number(inputs.years);
  const changeYears = (years: string) => update({inputs: {...inputs, years}});
  return <section className="panel assumptions" aria-label="Projection setup">
    <div className="v-row">
      <h2><SlidersHorizontal/>Your plan</h2>
      <button className="v-link" onClick={reset} title="Restore the example portfolio and plan"><RotateCcw size={14}/>Reset</button>
    </div>
    {run && <div className="pj-source">
      <Dropdown label="Start from" value={selected?.name ?? ""} options={[
        {label: "Custom balance", value: ""},
        ...run.result.series.map(s => ({label: s.name, value: s.name, detail: cash(s.balances.at(-1)!)})),
      ]} onChange={source => {
        const series = run.result.series.find(s => s.name === source);
        update({source, inputs: series ? {
          ...inputs, initial: series.balances.at(-1)!.toFixed(2), monthly: String(Number(run.draft.monthly)),
        } : inputs});
      }}/>
      {selected && <small>Backtest ending {formatDate(run.result.dates.at(-1)!)}
        {selected.cagr != null && " · " + signedPct(selected.cagr) + " CAGR"}</small>}
    </div>}
    <div className="funding">
      <div className="v-pairs">
        <Field editor={editor} id="initial" unit="$" label="Starting balance"/>
        <Field editor={editor} id="monthly" unit="$" label="Monthly deposit"/>
        <Field editor={editor} id="increase" unit="%" label="Deposit increase / yr"/>
        <Field editor={editor} id="inflation" unit="%" label="Annual inflation"/>
      </div>
      <Dropdown<ProjectionSession["rebalance"]> label="Rebalance" value={rows.length === 1 ? "never" : rebalance}
        onChange={rebalance => update({rebalance})} options={rows.length === 1 ? [
          {value: "never", label: "Never", disabled: true},
        ] : [
          {value: "never", label: "Never"}, {value: "monthly", label: "Monthly"},
          {value: "quarterly", label: "Quarterly"}, {value: "annually", label: "Annually"},
        ]}/>
    </div>
    <div className="v-years time">
      <Field editor={editor} id="years" label="Time horizon" unit="years" inline/>
      <input type="range" aria-label="Projection years" min="1" max={MAX_YEARS} value={years}
        style={{"--portion": (years - 1) * 100 / (MAX_YEARS - 1) + "%"} as CSSProperties}
        onChange={e => changeYears(e.target.value)}/>
      <div className="timeline-picks" role="group" aria-label="Projection period">
        {[1, 10, 20, 30, 40, 50].map(n => <button key={n} aria-pressed={years === n}
          onClick={() => changeYears(String(n))}>{n}Y</button>)}
      </div>
    </div>
  </section>;
}

function Goal({editor, end, hit, dates}: {editor: Editor; end?: number; hit?: number; dates: string[]}) {
  const {session: {inputs, real, showGoal}, update} = editor;
  const diff = end == null ? null : (Math.round(end * 100) - Math.round(Number(inputs.goal) * 100)) / 100;
  const reached = hit === undefined ? "Not reached" : hit === 0 ? "Today" : prettyDate(dates[hit]);
  const status = diff === null ? "Balance vs. goal" : diff < 0 ? "Shortfall" : diff > 0 ? "Above goal" : "Goal met";
  return <section className="panel goal-card" aria-label="Time to goal">
    <div className="v-row">
      <h2><Target/>Goal</h2>
      <label className="chart-check">
        <input type="checkbox" checked={showGoal} onChange={e => update({showGoal: e.target.checked})}/>Show on chart
      </label>
    </div>
    <Field id="goal" label={real ? "Target in today’s dollars" : "Target balance"} unit="$" editor={editor} inline/>
    <div className="goal-results">
      <div className="v-row"><span>First reached</span><strong>{end == null ? "—" : reached}</strong></div>
      <div className="v-row">
        <span>{status}{end != null && " in " + prettyDate(dates.at(-1)!)}</span>
        <strong className={diff == null ? "" : diff < 0 ? "loss" : "profit"} title={money(diff)}>
          {diff == null ? "—" : diff === 0 ? "On target" : diff < 0 ? cash(Math.abs(diff)) : sign(diff)}
        </strong>
      </div>
    </div>
  </section>;
}

export default function Projection() {
  const cache = useTabCache();
  const [session, setSession] = useState(() => cache.projection ?? example());
  const [revision, setRevision] = useState(0);
  const {rows, inputs, real, period, rebalance, mode, showGoal} = session;
  const today = todayEastern();
  const histories = useReturns(rows.map(row => row.symbol), period, revision);
  const series = useMemo(() => resolveRates(rows, histories), [rows, histories]);
  const plan = useMemo(() => planOf(inputs), [inputs]);
  const result = useMemo(() => {
    const {points, cagr} = forecast(plan, real, series, rebalance);
    if (!points.length) return null;
    return {points, cagr, plan, series, hit: firstHit(points, plan.goal), dates: datesFrom(today, plan.years)};
  }, [today, plan, real, series, rebalance]);
  const [previous, remember] = useState(result);
  const pending = series.some(item => item.pending);
  const display = result ?? (pending ? null : previous);
  useEffect(() => { cache.projection = session; }, [cache, session]);
  useEffect(() => { if (result) remember(result); }, [result]);
  const update: Editor["update"] = changes => setSession(current => ({...current, ...changes}));
  const editor = {session, update, errors: issues(plan)};
  function reset() {
    setSession(example());
    remember(null);
    setRevision(current => current + 1);
  }

  return <main className="pj">
    <header>
      <h1>Portfolio projection</h1>
      <div className="market-segment" role="group" aria-label="Dollar basis">
        <button aria-pressed={!real} onClick={() => update({real: false})}>Nominal</button>
        <button aria-pressed={real} onClick={() => update({real: true})}>Today’s dollars</button>
      </div>
    </header>
    {!result && display && <p className="issue" role="alert">Showing the last valid projection. Check the highlighted inputs.</p>}
    <div className="dashboard" key={revision}>
      {display ? <ProjectionChart {...display} show={showGoal} mode={mode} setMode={mode => update({mode})}/> :
        <section className="panel chart-card" aria-label="Portfolio growth">
          <div className="blank" role={pending ? "status" : "alert"}>
            {pending ? "Loading historical returns…" : "Check your holdings and enter a projected CAGR for each ticker."}
          </div>
        </section>}
      <Holdings session={session} series={series} update={update}/>
      <Settings editor={editor} reset={reset}/>
      <Goal editor={editor} hit={result?.hit} dates={result?.dates ?? []} end={result?.points.at(-1)?.balance}/>
    </div>
  </main>;
}
