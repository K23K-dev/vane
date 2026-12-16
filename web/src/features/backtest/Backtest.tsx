import { useEffect, useRef, useState, type FormEvent } from "react";
import { Check, CircleAlert, Copy, Equal, Layers3, Pencil, Play, Plus, RotateCcw, SlidersHorizontal, Trash2, X } from "lucide-react";
import { formatDate, todayEastern } from "../../lib/format";
import PriceImport from "./PriceImport";
import { archiveSymbols, funds, hosted } from "./publicFunds";
import { earliest, equalWeights, example, useBacktest, yearsBefore, type Allocation, type Basket, type Draft } from "./useBacktest";
import BacktestPerformance from "./BacktestPerformance";
import EntryEditor from "./EntryEditor";
import EntryActivity from "./EntryActivity";
import DateField from "../../components/DateField";
import Dropdown from "../../components/Dropdown";
import PortfolioChart, { seriesColor } from "./PortfolioChart";
import "./Backtest.css";

type Edit = { draft: Draft; change: (next: Draft) => void };

function Settings({draft, change}: Edit) {
  return <section aria-label="Backtest settings">
    <div className="bt-section-head">
      <h2><SlidersHorizontal size={16} aria-hidden="true"/>Setup</h2>
      <button type="button" onClick={() => change(example())}><RotateCcw size={13}/>Reset</button>
    </div>
    <div className="bt-settings">
      {(["start", "end"] as const).map(key => <DateField key={key}
        label={key === "start" ? "Start date" : "End date"} value={draft[key]} min={earliest} max={todayEastern()}
        onChange={date => change({...draft, [key]: date})}/>)}
      {(["initial", "monthly"] as const).map(key => <label key={key}>
        {key === "initial" ? "Initial investment" : "Monthly deposit"}
        <span className="bt-money">
          <input type="number" inputMode="decimal" step=".01" min={key === "initial" ? 1 : 0}
            max={1e9} placeholder="0" value={draft[key]} onChange={e => change({...draft, [key]: e.target.value})}/>
        </span>
      </label>)}
      <Dropdown<Draft["rebalance"]> label="Rebalance" value={draft.rebalance}
        onChange={rebalance => change({...draft, rebalance})} options={[
          {value: "never", label: "Never"}, {value: "monthly", label: "Monthly"},
          {value: "quarterly", label: "Quarterly"}, {value: "annually", label: "Annually"},
        ]}/>
    </div>
  </section>;
}

function PortfolioEditor({basket, index, count, initial, update, remove, duplicate, imported}: {
  basket: Basket; index: number; count: number; update: (next: Basket) => void; remove: () => void;
  initial: number; duplicate: () => void; imported: string[];
}) {
  const {name, holdings} = basket;
  const total = holdings.reduce((sum, h) => sum + Number(h.weight), 0);
  const valid = Math.abs(total - 100) <= .005 && holdings.every(h => Number(h.weight) > 0);
  const prefix = "Portfolio " + (index+1);
  function edit(i: number, patch: Partial<Allocation>) {
    const autoName = hosted && holdings.length === 1 && patch.symbol
      && (name === holdings[0].symbol || name === funds.get(holdings[0].symbol)?.split(" · ").at(-1));
    const nextName = autoName && patch.symbol ? funds.get(patch.symbol)?.split(" · ").at(-1) ?? patch.symbol : name;
    update({...basket, name: nextName, holdings: holdings.map((h, j) => i === j ? {...h, ...patch} : h)});
  }
  function add() {
    const weight = total < 100 ? String(Math.round((100 - total) * 100) / 100) : "";
    update({...basket, holdings: [...holdings, {symbol: "", weight}]});
  }
  return <section className="bt-basket" aria-label={prefix}>
    <div className="bt-basket-head">
      <i className="bt-dot" style={{background:seriesColor(index)}}/>
      <label>
        <input value={name} maxLength={30} aria-label={prefix + " name"} placeholder={prefix}
          onChange={e => update({...basket, name: e.target.value})}/>
        <Pencil size={13} aria-hidden="true"/>
      </label>
      <span data-valid={valid}>{valid && <Check size={13} aria-hidden="true"/>}{Number(total.toFixed(2))}%</span>
      {count < 3 && <button type="button" className="bt-copy" onClick={duplicate} aria-label={"Duplicate " + prefix}
        title="Duplicate portfolio"><Copy size={14} aria-hidden="true"/></button>}
      {count > 1 && <button type="button" className="bt-remove" onClick={remove} aria-label={"Remove " + prefix}>
        <Trash2 size={14} aria-hidden="true"/></button>}
    </div>
    {holdings.map((h, i) => <div className="bt-holding" key={i}>
      <i aria-hidden="true"><span style={{background: seriesColor(index),
        width: Math.min(100, Math.max(0, Number(h.weight))) + "%"}}/></i>
      {hosted ? <select aria-label={prefix + " ticker " + (i+1)} value={h.symbol}
        onChange={e => edit(i, {symbol:e.target.value})}>
        <option disabled value="">Choose a fund</option>
        {imported.length > 0 && <optgroup label="Imported CSVs">
          {imported.map(s => <option key={s} value={s}>{s} · CSV</option>)}
        </optgroup>}
        <optgroup label="Thrift Savings Plan">
          {[...funds].map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </optgroup>
        <optgroup label="Historical only · ends Nov 2017">
          {[...archiveSymbols].filter(s => !imported.includes(s)).map(s =>
            <option key={s} value={s}>{s} · 2017</option>)}
        </optgroup>
      </select> : <input aria-label={prefix + " ticker " + (i+1)} value={h.symbol} placeholder="Ticker" maxLength={14}
        autoComplete="off" spellCheck={false} autoCapitalize="characters"
        onChange={e => edit(i, {symbol:e.target.value.toUpperCase()})}/>}
      <label><input type="number" aria-label={prefix + " weight " + (i+1)} inputMode="decimal"
        min=".01" max="100" step=".01" placeholder="0" value={h.weight} onChange={e => edit(i,{weight:e.target.value})}/>
        <span aria-hidden="true">%</span></label>
      <button type="button" className="bt-remove" disabled={holdings.length === 1}
        onClick={() => update({...basket, holdings: holdings.filter((_, j) => j !== i)})}
        aria-label={"Remove holding " + (i+1) + " from " + prefix}><X size={15} aria-hidden="true"/></button>
    </div>)}
    <div className="bt-basket-actions">
      <button type="button" onClick={add} disabled={holdings.length >= 10}><Plus size={14}/>Add holding</button>
      {holdings.length > 1 && <button type="button" onClick={() => update({...basket, holdings: equalWeights(holdings)})}>
        <Equal size={14}/>Equal weight</button>}
    </div>
    <EntryEditor entry={basket.entry} initial={initial} prefix={prefix} change={entry => update({...basket, entry})}/>
  </section>;
}

function Allocations({draft, change, imported}: Edit & {imported: string[]}) {
  const {portfolios} = draft;
  function set(portfolios: Basket[]) { change({...draft, portfolios}); }
  function add() {
    let n = portfolios.length + 1;
    while (portfolios.some(p => p.name === "Portfolio " + n)) n++;
    set([...portfolios, {name:"Portfolio " + n, holdings:[{symbol:"", weight:"100"}]}]);
  }
  function duplicate(basket: Basket) {
    const base = basket.name.trim().replace(/ [23]$/, "").slice(0, 25) || "Portfolio";
    let n = 2;
    while (portfolios.some(p => p.name.trim().toLowerCase() === base.toLowerCase() + " " + n)) n++;
    set([...portfolios, {...basket, name:base + " " + n}]);
  }
  return <section className="bt-allocations" aria-label="Allocations">
    <div className="bt-section-head">
      <h2><Layers3 size={17} aria-hidden="true"/>Allocations</h2>
      {portfolios.length < 3 && <button type="button" className="bt-more" onClick={add}>
        <Plus aria-hidden="true" size={14}/>Add portfolio
      </button>}
    </div>
    {portfolios.map((basket, i) => <PortfolioEditor key={i} index={i} basket={basket} count={portfolios.length}
      initial={Number(draft.initial)} duplicate={() => duplicate(basket)} imported={imported}
      update={next => set(portfolios.map((p,j) => i === j ? next : p))}
      remove={() => set(portfolios.filter((_,j) => i !== j))}/>)}
  </section>;
}

export default function Backtest() {
  const {draft, run, change, submit, error, dirty, busy, imports, addImports} = useBacktest();
  const [editing, setEditing] = useState(dirty);
  const page = useRef<HTMLElement>(null);
  const reveal = useRef(false);
  const end = draft.end || todayEastern();
  const usingArchive = hosted && draft.portfolios.some(p => p.holdings.some(h =>
    archiveSymbols.has(h.symbol) && !imports.has(h.symbol)));
  function request(event: FormEvent) {
    event.preventDefault();
    reveal.current = true;
    submit(draft);
  }
  useEffect(() => {
    if (error) setEditing(true);
    if (busy || !reveal.current) return;
    reveal.current = false;
    if (!error && run && !dirty && window.matchMedia?.("(max-width: 880px)").matches) {
      setEditing(false);
      page.current?.scrollIntoView?.({block: "start"});
    }
  }, [busy, error, dirty, run]);

  return <main className="bt" ref={page} data-editing={editing}>
    <header><h1>Portfolio backtest</h1>
      <button type="button" className="bt-edit" aria-expanded={editing} aria-controls="bt-editor"
        onClick={() => setEditing(!editing)}>
        <SlidersHorizontal size={14}/>{editing ? "Hide setup" : "Edit portfolios"}
      </button>
      <div className="market-range" role="group" aria-label="Backtest period">
        {[1, 3, 5, 10, 0].map(n => {
          const start = n ? yearsBefore(end, n) : earliest;
          return <button type="button" key={n} aria-pressed={draft.start === start}
            onClick={() => submit({...draft, start, end})}>{n ? n+"Y" : "Max"}</button>;
        })}
      </div>
    </header>
    {hosted && <div className="bt-sources">
      <span><a href="https://www.tsp.gov/fund-performance/share-price-history/" target="_blank" rel="noreferrer">TSP funds</a>
        {run && <> · Last shared close {formatDate(run.result.dates.at(-1))}</>}
        {" · "}<a href="https://fred.stlouisfed.org/series/DGS3MO" target="_blank" rel="noreferrer">Treasury rates</a>
      </span>
      <span>
        <a href="https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs"
          target="_blank" rel="noreferrer">Stock &amp; ETF archive</a> ends Nov 2017
        <button type="button" disabled={busy} onClick={() => {
          const archiveEnd = "2017-11-10";
          if (usingArchive) {
            submit({...draft, end: archiveEnd, start: draft.start < archiveEnd ? draft.start : yearsBefore(archiveEnd, 10)});
          } else {
            submit({...example(), start: yearsBefore(archiveEnd, 10), end: archiveEnd,
              portfolios: ["SPY", "QQQ"].map(symbol => ({name:symbol, holdings:[{symbol, weight:"100"}]}))});
          }
        }}>{usingArchive ? "Use archive dates" : "Compare SPY & QQQ"}</button>
      </span>
    </div>}
    <div className="bt-workspace">
      <form className="panel bt-editor" id="bt-editor" noValidate onSubmit={request}>
        <Settings draft={draft} change={change}/>
        {hosted && <PriceImport onImport={addImports} reserved={[...funds.keys()]}/>}
        <Allocations draft={draft} change={change} imported={[...imports.keys()]}/>
        <div className="bt-submit">
          {error && <p role="alert"><CircleAlert size={15}/>{error}</p>}
          <button type="submit" disabled={busy}><Play size={14} fill="currentColor"/>{busy ? "Running…" : "Run backtest"}</button>
        </div>
      </form>
      <div className="bt-results" aria-busy={busy}>
        {run ? <>
          {(dirty || busy) && <div className="bt-alert" role="status">{busy ? "Updating results…" : "Showing the previous run. Run backtest to update."}</div>}
          {run.result.warnings.map(text => <div className="bt-alert" key={text} role="status">{text}</div>)}
          <div className="panel"><PortfolioChart result={run.result}/></div>
          <BacktestPerformance result={run.result} rates={run.rates}/>
          <EntryActivity result={run.result} draft={run.draft}/>
        </> : <div className="panel bt-empty" role="status">
          {busy ? "Loading adjusted prices…" : "Check the settings and run your backtest."}
        </div>}
      </div>
    </div>
  </main>;
}
