import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown, ArrowUp, ArrowUpRight, ChevronLeft, ChevronRight, ListFilter, Search, ShieldCheck,
  SlidersHorizontal, Star, TrendingUp, Wallet, X,
} from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { fetchJson } from "../../lib/api";
import { formatDate, money } from "../../lib/format";
import { normalizeTicker } from "../../lib/ticker";
import { useTabCache } from "../../lib/tabCache";
import { multiple, percent } from "./screener";
import { useWatchlist } from "./useWatchlist";
import "./StockScreener.css";
import "./StockDetail.css";
import "./PublicScreener.css";

type Metric = number | null;
type Annual = {
  year: number; end: string; filed: string; accession: string;
  revenue: Metric; net_income: Metric; fcf: Metric; roic: Metric;
};
type Company = {
  symbol: string; name: string; sector: string; industry: string; cik: number;
  quality: Metric; roic: Metric; growth: Metric; margin: Metric; net_leverage: Metric; annual: Annual[];
};
type Snapshot = {as_of: string; source: string; stocks: Company[]};

// Only the public build uses the weekly Actions output. The bundled file is
// independently deployable and also works during a Pages outage.
const published = "https://k23k-dev.github.io/vane/sec-fundamentals.json";
async function readSnapshot(signal: AbortSignal): Promise<Snapshot> {
  if (import.meta.env.VITE_HOSTED_RESEARCH === "1") {
    try {
      const response = await fetch(published, {
        signal: AbortSignal.any([signal, AbortSignal.timeout(4000)]),
        credentials: "omit", referrerPolicy: "no-referrer", redirect: "error",
      });
      if (response.ok) {
        const snapshot: Snapshot = await response.json();
        if (snapshot.source === "SEC EDGAR · Original 10-K filings"
            && /^\d{4}-\d{2}-\d{2}$/.test(snapshot.as_of)
            && Array.isArray(snapshot.stocks) && snapshot.stocks.length >= 400
            && snapshot.stocks.every(s => typeof s.symbol === "string" && typeof s.name === "string"
              && Array.isArray(s.annual) && s.annual.length)) return snapshot;
      }
    } catch (error) {
      if (signal.aborted) throw error;
    }
  }
  return fetchJson<Snapshot>("/data/sec-fundamentals.json", signal);
}

const columns = [
  ["symbol", "Company"], ["sector", "Sector"], ["quality", "Quality"], ["roic", "3Y ROIC"],
  ["growth", "3Y sales CAGR"], ["margin", "Net margin"], ["net_leverage", "Net debt / EBITDA"],
  ["fcf", "Free cash flow"],
] as const;
type Column = typeof columns[number][0];
const limits = [
  ["quality", "Min quality"], ["roic", "Min 3Y ROIC (%)"], ["growth", "Min sales CAGR (%)"],
  ["margin", "Min net margin (%)"], ["net_leverage", "Max net debt / EBITDA"],
] as const;
const presets = [
  ["All stocks", ListFilter, "Annual SEC filings"],
  ["High quality", ShieldCheck, "Quality score of 75 or higher"],
  ["Growth", TrendingUp, "3Y sales growth of at least 10% a year and a positive net margin"],
  ["Cash generators", Wallet, "Positive free cash flow in each of the last four fiscal years"],
  ["Watchlist", Star, "Stocks you starred in this browser"],
] as const;
const initial = {
  search: "", sector: "", preset: 0, page: 0, key: "quality" as Column, asc: false,
  filters: {quality: "", roic: "", growth: "", margin: "", net_leverage: ""},
};
const sessions = new WeakMap<ReturnType<typeof useTabCache>, {state: typeof initial; snapshot: Snapshot}>();
const compact = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1,
});
const pageSize = 25;
const ticker = (s: Company) => normalizeTicker(s.symbol) || s.symbol;
const value = (s: Company, key: Column) => key === "fcf" ? s.annual.at(-1)?.fcf ?? null : s[key];
const format = (key: Column, n: Metric) => n == null ? "—" : key === "quality" ? String(n)
  : key === "net_leverage" ? multiple(n) : key === "fcf" ? compact.format(n) : percent(n);

function qualifies(s: Company, preset: number, watched: Set<string>) {
  switch (preset) {
    case 1: return (s.quality ?? 0) >= 75;
    case 2: return (s.growth ?? 0) >= 10 && (s.margin ?? 0) > 0;
    case 3: {
      const years = s.annual.slice(-4);
      return years.length === 4 && years.every(y => (y.fcf ?? 0) > 0);
    }
    case 4: return watched.has(ticker(s));
    default: return true;
  }
}

function Watch({s, active, toggle}: {s: Company; active: boolean; toggle: (symbol: string) => void}) {
  return <button className="sc-star" aria-pressed={active}
    aria-label={active ? "Remove " + s.symbol + " from watchlist" : "Add " + s.symbol + " to watchlist"}
    onClick={e => { e.stopPropagation(); toggle(s.symbol); }}>
    <Star size={16} fill={active ? "currentColor" : "none"} aria-hidden="true"/>
  </button>;
}

function Details({s, watched, toggle, close}: {
  s: Company; watched: boolean; toggle: (symbol: string) => void; close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    if (!element.showModal) { element.open = true; return; }
    element.showModal();
    return () => element.close();
  }, []);
  return <dialog className="stock-detail sec-detail" ref={dialog} aria-labelledby="sec-company"
    onCancel={e => { e.preventDefault(); close(); }} onClick={e => { if (e.target === e.currentTarget) close(); }}>
    <div className="sd-frame">
      <header>
        <div>
          <h2 id="sec-company">{s.symbol} <span>{s.name}</span></h2>
          <p>{[...new Set([s.sector, s.industry])].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="sd-actions">
          <Watch s={s} active={watched} toggle={toggle}/>
          <button onClick={close} aria-label="Close stock details"><X size={18}/></button>
        </div>
      </header>
      <div className="sd-body">
        <section className="sd-section">
          <dl className="sec-metrics">
            {columns.map(([key, label]) => key !== "symbol" && key !== "sector" &&
              <div key={key}><dt>{label}</dt><dd>{format(key, value(s, key) as Metric)}</dd></div>)}
          </dl>
          <details className="sec-method">
            <summary>How to read these numbers</summary>
            <p>Vane scores quality using average ROIC (25 points), years with positive free cash flow (20),
              net debt relative to EBITDA (20), earnings growth (15) and operating margin stability (10).
              The total is scaled from 90 to 100. All five inputs are required.</p>
            <p>ROIC averages three years of return on invested capital. Sales CAGR measures annualized revenue
              growth over three years. Net margin, leverage and free cash flow use the latest fiscal year.</p>
            <p>Financial and real estate companies are excluded from the quality score. A dash indicates
              missing or noncomparable figures.</p>
          </details>
        </section>
        <section className="sd-section">
          <h3>Annual results</h3>
          <p>USD · Select a filing date to open the original report on EDGAR.</p>
          {s.annual.length ? <table className="sec-annual">
            <thead><tr>{["Fiscal year end", "Revenue", "Net income", "Free cash flow", "ROIC", "Filed"].map(label =>
              <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{s.annual.slice().reverse().map(y =>
              <tr key={y.end}>
                <th scope="row"><time dateTime={y.end}>{y.end}</time></th>
                {([["revenue", "Revenue"], ["net_income", "Net income"], ["fcf", "Free cash flow"]] as const).map(([key, label]) =>
                  <td key={key} data-label={label} className="sd-amount" data-loss={(y[key] ?? 0) < 0}>{money(y[key], 0)}</td>)}
                <td data-label="ROIC">{percent(y.roic)}</td>
                <td data-label="Filed"><a target="_blank" rel="noreferrer" aria-label={"SEC filing " + y.filed}
                  href={"https://www.sec.gov/Archives/edgar/data/" + s.cik + "/" + y.accession.replaceAll("-", "") + "/" + y.accession + "-index.html"}>
                  {y.filed}<ArrowUpRight size={13} aria-hidden="true"/></a></td>
              </tr>)}</tbody>
          </table> : <p>Annual results unavailable.</p>}
        </section>
      </div>
      <footer>
        <a href={"https://www.sec.gov/edgar/browse/?CIK=" + s.cik} target="_blank" rel="noreferrer">
          All SEC filings<ArrowUpRight size={15} aria-hidden="true"/>
        </a>
        <p>CIK {s.cik}</p>
      </footer>
    </div>
  </dialog>;
}

export default function PublicScreener() {
  const cache = useTabCache();
  const [data, setData] = useState(() => sessions.get(cache)?.snapshot);
  const [state, setState] = useState(() => sessions.get(cache)?.state ?? initial);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [selected, select] = useState<Company>();
  const [expanded, setExpanded] = useState(false);
  const {symbols, toggle, persistent} = useWatchlist();
  const panel = useRef<HTMLDivElement>(null);
  const {search, sector, preset, filters, key, asc} = state;
  const update = (patch: Partial<typeof state>) => setState(prev => ({...prev, page: 0, ...patch}));

  useEffect(() => {
    if (data) return;
    const controller = new AbortController();
    const {signal} = controller;
    setError(false);
    readSnapshot(signal).then(snapshot => {
      if (!Array.isArray(snapshot.stocks) || !snapshot.stocks.length) throw new Error();
      if (!signal.aborted) setData(snapshot);
    }).catch(() => { if (!signal.aborted) setError(true); });
    return () => controller.abort();
  }, [data, attempt]);
  useEffect(() => { if (data) sessions.set(cache, {state, snapshot: data}); }, [data, state, cache]);

  const sectors = useMemo(() => [...new Set(data?.stocks.map(s => s.sector).filter(Boolean))].sort(), [data]);
  const universe = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data?.stocks ?? []).filter(s => (!sector || s.sector === sector)
      && (!q || ticker(s).toLowerCase().includes(q.replace(".", "-")) || s.name.toLowerCase().includes(q))
      && limits.every(([field]) => {
        const n = s[field];
        return !filters[field] || (n != null && (field === "net_leverage" ? n <= +filters[field] : n >= +filters[field]));
      }));
  }, [data, search, sector, filters]);
  const counts = presets.map((_, i) => universe.filter(s => qualifies(s, i, symbols)).length);
  const rows = universe.filter(s => qualifies(s, preset, symbols)).sort((a, b) => {
    const x = value(a, key), y = value(b, key);
    if (x == null || y == null) return Number(x == null) - Number(y == null) || a.symbol.localeCompare(b.symbol);
    const diff = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return (asc ? diff : -diff) || a.symbol.localeCompare(b.symbol);
  });
  const pages = Math.ceil(rows.length / pageSize);
  const page = Math.min(state.page, Math.max(0, pages - 1));
  const start = page * pageSize;
  const turn = (page: number) => { update({page}); panel.current?.scrollIntoView?.({block: "start"}); };
  const active = Object.values(filters).filter(Boolean).length;
  const reset = () => { setState(initial); setExpanded(false); };

  return <main className="screener sec-screen">
    <header className="market-title-row">
      <div><h1>Stock screener</h1>
        {data && <p>{data.stocks.length.toLocaleString("en-US")} stocks · SEC filings through <time dateTime={data.as_of}>{formatDate(data.as_of)}</time></p>}
      </div>
      {(search || sector || active > 0 || preset !== 0) &&
        <button className="market-refresh" onClick={reset}>Reset</button>}
    </header>
    {!persistent && <p className="market-issue" role="status">Watchlist changes will only last for this session.</p>}
    <div ref={panel} className="panel sc-panel">
      {!data ? <div className="sc-empty" role={error ? "alert" : "status"}>
        {error ? <><strong>Couldn’t load SEC filings</strong>
          <button onClick={() => setAttempt(n => n + 1)}>Try again</button></> : <strong>Loading SEC filings…</strong>}
      </div> : <>
        <div className="sc-presets" role="group" aria-label="Screen presets">
          {presets.map(([label, Icon], i) => <button key={label} className={i === 4 ? "sc-watch-tab" : undefined}
            aria-pressed={i === preset} onClick={() => update({preset: i, key: i === 2 ? "growth" : i === 3 ? "fcf" : "quality", asc: false})}>
            <Icon size={16} aria-hidden="true"/>{label}<span>{counts[i]}</span>
          </button>)}
        </div>
        <div className="sc-tools">
          <div className="sc-search">
            <Search size={16} aria-hidden="true"/>
            <input type="search" placeholder="Search ticker or company" aria-label="Search ticker or company"
              value={search} onChange={e => update({search: e.target.value})}/>
            {search && <button aria-label="Clear search" onClick={() => update({search: ""})}><X size={15}/></button>}
          </div>
          <Dropdown label="Sector" hideLabel value={sector} onChange={sector => update({sector})}
            options={[{value: "", label: "All sectors"}, ...sectors.map(s => ({value: s, label: s}))]}/>
          <button className="sc-filter" aria-controls="sec-criteria" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <SlidersHorizontal size={15} aria-hidden="true"/>Filters{active > 0 && <span>{active}</span>}
          </button>
          <span className="sc-summary" role="status">{rows.length} {rows.length === 1 ? "match" : "matches"}</span>
        </div>
        <div id="sec-criteria" className="sc-criteria" hidden={!expanded}>
          <div className="sc-limits">
            {limits.map(([field, label]) => <label key={field}>{label}
              <input type="number" step="any" placeholder="Any" value={filters[field]}
                onChange={e => update({filters: {...filters, [field]: e.target.value}})}/>
            </label>)}
          </div>
          <div className="sc-checks"><button onClick={() => update({filters: initial.filters})}>Clear criteria</button></div>
        </div>
        {preset !== 0 && <p className="sec-rule">{presets[preset][2]}</p>}
        {rows.length ? <>
          <table className="sc-table sec-table">
            <caption className="sr-only">Stocks by annual SEC results</caption>
            <thead><tr>{columns.map(([field, label]) => {
              const Arrow = asc ? ArrowUp : ArrowDown;
              return <th scope="col" key={field} aria-sort={field === key ? asc ? "ascending" : "descending" : undefined}>
                <button onClick={() => update({key: field, asc: field === key ? !asc : ["symbol", "sector", "net_leverage"].includes(field)})}>
                  {field === key && <Arrow size={13} aria-hidden="true"/>}{label}
                </button>
              </th>;
            })}<th aria-label="Details"/></tr></thead>
            <tbody>{rows.slice(start, start + pageSize).map(s => <tr key={s.symbol} onClick={() => select(s)}>
              <th scope="row"><div className="sc-name">
                <Watch s={s} active={symbols.has(ticker(s))} toggle={toggle}/>
                <button className="sc-company" aria-label={"View " + s.symbol + " details"}>
                  <span><strong>{s.symbol}</strong><small>{s.name}</small></span>
                </button>
              </div></th>
              <td className="sc-sector">{s.sector}</td>
              <td className="sc-score">{s.quality == null ? "—" : <span>
                <i aria-hidden="true"><i style={{width: s.quality + "%"}}/></i>{s.quality}</span>}</td>
              <td>{percent(s.roic)}</td><td>{percent(s.growth)}</td><td>{percent(s.margin)}</td>
              <td>{multiple(s.net_leverage)}</td><td>{format("fcf", s.annual.at(-1)?.fcf ?? null)}</td>
              <td className="sc-arrow"><ChevronRight size={15} aria-hidden="true"/></td>
            </tr>)}</tbody>
          </table>
          <footer>
            <span>{start + 1}–{Math.min(start + pageSize, rows.length)} of {rows.length}</span>
            {pages > 1 && <div>
              <button aria-label="Previous page" disabled={!page} onClick={() => turn(page-1)}><ChevronLeft size={16}/></button>
              {page+1} / {pages}
              <button aria-label="Next page" disabled={page+1 >= pages} onClick={() => turn(page+1)}><ChevronRight size={16}/></button>
            </div>}
          </footer>
        </> : <div className="sc-empty" role="status">
          <strong>{preset === 4 && !symbols.size ? "Your watchlist is empty" : "No matches for this screen"}</strong>
          {preset === 4 && !symbols.size && <span>Star a company to save it here.</span>}
          <button onClick={reset}>Show all stocks</button>
        </div>}
      </>}
    </div>
    {selected && <Details s={selected} watched={symbols.has(ticker(selected))} toggle={toggle} close={() => select(undefined)}/>}
  </main>;
}
