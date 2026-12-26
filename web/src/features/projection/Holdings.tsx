import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { Info, Layers3, Plus, X } from "lucide-react";
import TickerInput from "../../components/TickerInput";
import symbols from "../../lib/symbols.json";
import { isPriceTicker, yahooTicker } from "../../lib/ticker";
import { companyTicker, suggestions } from "../../lib/tickerSearch";
import { archiveSymbols, funds, hosted } from "../backtest/publicFunds";
import { asPct, tick } from "./format";
import { allocate, historyDates, type Holding, type ProjectionSession, type Series, weightError } from "./portfolio";

const names: Record<string, string> = symbols;

// Offer the public funds and mark older or unavailable history before selection.
function publicSuggestions(value: string) {
  const query = yahooTicker(value);
  const matches = [...funds].filter(([id, name]) =>
    id.startsWith(query) || name.toUpperCase().includes(query));
  const stocks = suggestions(value).map(({ticker, name}) => ({
    ticker, name: name + (archiveSymbols.has(ticker) ? " · Archive to 2017" : " · Custom rate"),
  }));
  return [...matches.map(([ticker, name]) => ({ticker, label: ticker, name})), ...stocks];
}

function Ticker({symbol, index, choose, cancel, used}: {
  symbol: string; index: number; choose: (symbol: string) => void; cancel?: () => void; used: string[];
}) {
  const [draft, setDraft] = useState(tick(symbol));
  const [error, setError] = useState("");
  const form = useRef<HTMLFormElement>(null);
  const errorId = useId();
  const label = "Ticker " + (index + 1);
  const name = (hosted && funds.get(symbol)) || names[symbol];
  useEffect(() => {
    if (!symbol) form.current?.querySelector("input")?.focus();
  }, [symbol]);

  function commit(value: string) {
    const match = companyTicker(value);
    const next = yahooTicker(match ?? value);
    if (match === null || !isPriceTicker(next) || used.includes(next)) {
      setError(used.includes(next) ? "This ticker is already in the portfolio." :
        match === null ? "Select a share class from the suggestions." : "Enter a valid ticker.");
      return;
    }
    setError("");
    setDraft(tick(next));
    if (next !== symbol) choose(next);
  }

  return <form ref={form} className="ticker-wrap" onSubmit={event => {
    event.preventDefault();
    commit(draft);
  }} onBlur={() => {
    if (!draft.trim()) {
      setDraft(tick(symbol));
      setError("");
    } else if (draft !== tick(symbol)) commit(draft);
  }}>
    <label className="v-field-control ticker-input" title={name}>
      <TickerInput label={label} value={draft} suggest={hosted ? publicSuggestions : undefined}
        placeholder="Ticker or name" errorId={error ? errorId : undefined}
        onChange={value => { setDraft(value.toUpperCase()); setError(""); }} onSelect={commit}
        onCancel={() => { setError(""); setDraft(tick(symbol)); cancel?.(); }}/>
      {name && !error && <span className="company">{name}</span>}
    </label>
    {error && <small className="issue" id={errorId} role="alert">{error}</small>}
  </form>;
}

function Rate({item, heading, change}: {item: Series; heading: string; change: (rate?: string) => void}) {
  const {symbol, history, rate, value, linked, unavailable, error} = item;
  const name = tick(symbol);
  const previous = useRef<string | undefined>(undefined);
  const adjusted = Number.isFinite(rate) && Math.abs(rate) <= 50 ? rate : 0;
  // Keep the scale fixed while dragging, including when returning from an extreme value.
  const [drag, setDrag] = useState(false);
  const [wide, setWide] = useState(false);
  const expanded = drag ? wide : adjusted < -10 || adjusted > 25;
  const min = expanded ? -50 : -10, max = expanded ? 50 : 25;
  const restore = "Use historical CAGR for " + name;
  const label = linked ? "Following historical CAGR for " + name : unavailable ? "Historical CAGR for " + name : restore;
  return <>
    <button type="button" className="historic" aria-label={label} data-period={heading} disabled={unavailable || linked}
      title={[label, historyDates(history), history.error].filter(Boolean).join(" · ")}
      onClick={() => change()}>
      {history.loading ? "…" : history.cagr == null ? (value ? "Custom" : "—") : asPct(history.cagr)}
    </button>
    <div className="applied-rate v-years">
      <input type="range" aria-label={"Adjust CAGR for " + name} min={min} max={max} step=".1" value={adjusted}
        style={{"--portion": (adjusted - min) * 100 / (max - min) + "%"} as CSSProperties}
        onPointerDown={() => { setWide(expanded); setDrag(true); }}
        onPointerUp={() => setDrag(false)} onPointerCancel={() => setDrag(false)}
        onChange={event => change(event.target.value)}/>
      <label className={"v-field-control rate-input" + (error ? " invalid" : "")}
        title={linked ? "Follows history. Type to override." : "Custom projected CAGR"}>
        <input type="number" inputMode="decimal" aria-label={"Projected CAGR for " + name}
          aria-invalid={!!error} aria-describedby={error ? "rate-" + symbol : undefined} value={value}
          min={-50} max={50} step="any" placeholder={history.loading ? "…" : "Rate"}
          onFocus={event => { previous.current = linked ? undefined : value; event.currentTarget.select(); }}
          onChange={event => change(event.target.value)}
          onKeyDown={event => {
            if (event.key === "Escape") change(previous.current);
            if (event.key === "Escape" || event.key === "Enter") event.currentTarget.blur();
            if (event.key === "ArrowUp" || event.key === "ArrowDown") {
              event.preventDefault();
              const step = (event.key === "ArrowUp" ? 1 : -1) * (event.shiftKey ? 1 : .1);
              change(String(Math.max(-50, Math.min(50, Number((adjusted + step).toFixed(6))))));
            }
          }}/>
        <span aria-hidden="true">%</span>
      </label>
    </div>
  </>;
}

type Props = {
  session: ProjectionSession;
  series: Series[];
  update: (changes: Partial<ProjectionSession>) => void;
};

export default function Holdings({session, series, update}: Props) {
  const {rows, period} = session;
  const [adding, setAdding] = useState(false);
  const [details, setDetails] = useState(false);
  const error = weightError(rows);
  const historyHeading = series.some(item => item.history.partial) ? "Past CAGR" : period + "Y CAGR";

  function change(index: number, patch: Partial<Holding>) {
    update({rows: rows.map((row, i) => i === index ? {...row, ...patch} : row)});
  }

  return <section className="panel ledger-holdings" aria-label="Holdings">
    <div className="v-row hold-controls">
      <h2><Layers3/>Holdings<button className="v-link info-icon" aria-label="About CAGR"
        aria-expanded={details} onClick={() => setDetails(!details)}><Info size={15}/></button></h2>
      <div className="hold-history">
        <span>History</span>
        <div role="group" aria-label="Historical period" className="market-range">
          {[1, 3, 5, 10].map(n => <button key={n} aria-pressed={period === n}
            onClick={() => update({period: n})}>{n}Y</button>)}
        </div>
      </div>
    </div>
    {details && <div className="method">
      <p>Historical CAGR measures annualized growth over the dates shown for each holding.
        If a fund has a shorter history, the calculation starts at its first price.</p>
      <p>Edit a projected rate to keep it fixed. Select its historical percentage to follow history again.</p>
      <p>Each holding compounds monthly. The starting balance and month-end deposits follow the target weights.
        Rebalancing restores those weights at the selected interval. Portfolio CAGR excludes deposits and inflation.</p>
      <p>{hosted ? "TSP share prices and the historical archive." : "Yahoo Finance adjusted closes."} Past returns don’t predict future results.</p>
    </div>}
    <div className="position-list">
      <div className="position-grid position-head" aria-hidden="true">
        <span>{hosted ? "Asset" : "Ticker"}</span><span>Weight</span><span>{historyHeading}</span><span>Projected CAGR</span>
      </div>
      {series.map((item, index) => {
        const {symbol, history} = item;
        const range = (details || history.archive) && historyDates(history);
        return <div key={symbol} className="position-row" data-linked={item.linked}>
          <div className="position-grid">
            <div className="position-ticker">
              <i style={{background: item.color}}/>
              <Ticker symbol={symbol} index={index} used={rows.filter(r => r.symbol !== symbol).map(r => r.symbol)}
                choose={next => change(index, {symbol: next, custom: undefined})}/>
            </div>
            <label className="weight v-field-control">
              <input type="number" aria-label={"Weight for " + tick(symbol)} value={rows[index].weight}
                min={0} max={100} step="any" inputMode="decimal" readOnly={rows.length === 1}
                onFocus={e => e.target.select()} onChange={e => change(index, {weight: e.target.value})}/>
              <span aria-hidden="true">%</span>
            </label>
            <Rate item={item} heading={historyHeading} change={custom => change(index, {custom})}/>
            {rows.length > 1 && <button aria-label={"Remove " + tick(symbol)} className="v-link remove-position"
              onClick={() => update({rows: allocate(rows.filter(row => row.symbol !== symbol))})}><X size={16}/></button>}
          </div>
          {item.error && <div className="issue" id={"rate-" + symbol}>{history.error} {item.error}</div>}
          {range && <div className="per-range">{range}</div>}
        </div>;
      })}
      {adding && <div className="position-grid new-holding">
        <div className="position-ticker">
          <Ticker symbol="" index={rows.length} used={rows.map(r => r.symbol)} cancel={() => setAdding(false)}
            choose={symbol => { update({rows: allocate(rows, symbol)}); setAdding(false); }}/>
        </div>
        <span className="newweight">{Number((100 / (rows.length + 1)).toFixed(2))}%</span>
        <button className="v-link remove-position" aria-label="Cancel holding" onClick={() => setAdding(false)}><X size={16}/></button>
      </div>}
      {error && <div className="issue">{error}</div>}
    </div>
    <div className="hold-footer">
      {rows.length < 10 && !adding && <button className="v-link add-position"
        onClick={() => setAdding(true)}><Plus size={15}/>Add holding</button>}
      {rows.length > 1 && <button className="v-link equal"
        onClick={() => update({rows: allocate(rows, undefined, true)})}>Equal weights</button>}
    </div>
  </section>;
}
