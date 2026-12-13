import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown, ArrowUp, ArrowUpRight, ChevronLeft, ChevronRight, ListFilter, RefreshCw, Star, TriangleAlert,
  Search, ShieldCheck, SlidersHorizontal, TrendingDown, X, ChartNoAxesCombined,
} from "lucide-react";
import { money } from "../../lib/format";
import {
  defaults, matches, multiple, percent, presets, sortStocks, stockStatus,
  type Filters, type Preset, type ScreenState, type SortKey, type Stock,
} from "./screener";
import { useTabCache } from "../../lib/tabCache";
import { useScan } from "./useScan";
import { tradingViewStockChart } from "../../lib/tradingView";
import { useWatchlist } from "./useWatchlist";
import { yahooTicker } from "../../lib/ticker";
import Dropdown from "../../components/Dropdown";
import { CompanyLogo } from "../../components/CompanyLogo";
import StockDetail from "./StockDetail";
import "./StockScreener.css";

const icons = { compounders: ShieldCheck, sale: TrendingDown, value: ChartNoAxesCombined, custom: SlidersHorizontal, watchlist: Star };
const order: Record<Preset, SortKey> = {
  compounders: "median_roic", sale: "drawdown", value: "valuation", custom: "market_cap", watchlist: "status",
};
const presetIds = Object.keys(presets) as Preset[];
const pageSize = 25;
const cap = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1});
const valueColumns: [SortKey, string][] = [
  ["symbol", "Company"], ["sector", "Sector"], ["price", "Price"], ["quality", "Quality"],
  ["valuation", "Value"], ["roic", "3Y ROIC"], ["ev_ebitda", "EV/EBITDA"], ["drawdown", "52W drop"], ["fcf_yield", "FCF yield"],
  ["market_cap", "Market cap"],
];
const compounderColumns: [SortKey, string][] = [
  ["symbol", "Company"], ["price", "Price"], ["drawdown", "52W drop"], ["median_roic", "10Y median ROIC"],
  ["fcf_cagr", "10Y FCF/sh CAGR"], ["pe", "P/E"], ["pe_rank", "P/E rank"], ["fcf_yield", "FCF yield"],
  ["yield_rank", "Yield rank"], ["status", "Status"],
];

function presetState(preset: Preset) {
  return {preset, filters: defaults(preset), sort: {key: order[preset], asc: preset === "sale" || preset === "watchlist"}, page: 0};
}
const initial: ScreenState = {...presetState("compounders"), index: "", sector: "", search: ""};

const limits = [
  ["minQuality", "Min quality"], ["minValue", "Min value score"], ["minRoic", "Min 3Y ROIC (%)"],
  ["maxLeverage", "Max net debt / EBITDA"], ["maxEV", "Max EV/EBITDA"], ["minYield", "Min FCF yield (%)"],
  ["minSafety", "Min safety margin (%)"], ["minDip", "Min 52W drop (%)"], ["maxPrice", "Max price ($)"],
  ["minCap", "Min cap ($B)"], ["minGrowth", "Min sales CAGR (%)"], ["minMargin", "Min net margin (%)"],
  ["minROE", "Min ROE (%)"], ["maxDebt", "Max debt / equity"], ["maxPE", "Max P/E"], ["maxRank", "Max P/E rank (%)"],
] as const;
const toggles = [
  ["compounder", "Compounders"], ["onSale", "On Sale"],
  ["positiveFCF", "Positive FCF"], ["profitable", "Profitable all 4 years"], ["steady", "No warning flags"], ["belowPeer", "P/E below peers"],
  ["below200", "Below 200D average"], ["options", "Cboe options"],
] as const;

function Criteria({ filters, change }: { filters: Filters; change: (f: Filters) => void }) {
  return <div className="sc-criteria" id="screen-filters">
    <div className="sc-limits">
      {limits.map(([key, label]) => <label key={key}>{label}
        <input type="number" step="any" placeholder="Any" value={filters[key]}
          onChange={e => change({...filters, [key]: e.target.value})}/>
      </label>)}
    </div>
    <div className="sc-checks">
      {toggles.map(([key, label]) => <label key={key}>
        <input type="checkbox" checked={filters[key]} onChange={e => change({...filters, [key]: e.target.checked})}/>
        {label}
      </label>)}
      <button onClick={() => change(defaults("custom"))}>Clear criteria</button>
    </div>
  </div>;
}

function Score({ value }: { value: number | null }) {
  return value == null ? <>—</> : <span>
    <i aria-hidden="true"><i style={{width: value + "%"}}/></i>{value}
  </span>;
}

function StockRow({stock: s, open, longTerm, watched, toggle}: {
  stock: Stock; open: () => void; longTerm: boolean; watched: boolean; toggle: () => void;
}) {
  const d = s.durability;
  const status = stockStatus(s);
  const drop = <td className="sc-drop"><span>
    {s.drawdown != null && <i aria-hidden="true"><i style={{width: Math.min(100, -s.drawdown) + "%"}}/></i>}
    {percent(s.drawdown)}</span></td>;
  return <tr onClick={open}>
    <th scope="row"><div className="sc-name">
      <button className="sc-star" aria-pressed={watched}
        aria-label={(watched ? "Remove " : "Add ") + s.symbol + (watched ? " from watchlist" : " to watchlist")}
        onClick={event => { event.stopPropagation(); toggle(); }}>
        <Star size={15} fill={watched ? "currentColor" : "none"} aria-hidden="true"/>
      </button>
      <button className="sc-company" aria-label={"View " + s.symbol + " details"}>
        <CompanyLogo symbol={s.symbol}/>
        <span><strong>{s.symbol}</strong>
          {!longTerm && status === "Review" && <TriangleAlert size={13} className="sc-risk" aria-label="Review flags"/>}
          <small>{s.name}</small></span>
      </button>
    </div></th>
    {!longTerm && <td className="sc-sector">{s.sector}</td>}
    <td className="sc-price">
      <a href={tradingViewStockChart(s.symbol, s.exchange)} target="_blank" rel="noreferrer" onClick={event => event.stopPropagation()}>
        <ArrowUpRight size={13} aria-hidden="true"/>{money(s.price)}
        <span className="sr-only"> · View {s.symbol} on TradingView</span>
      </a>
    </td>
    {longTerm ? <>
      {drop}
      <td>{percent(d?.median_roic ?? null)}</td>
      <td>{percent(d?.fcf_cagr ?? null)}</td>
      <td>{multiple(s.pe)}</td>
      <td className="sc-rank" data-cheap={d?.pe_rank != null && d.pe_rank <= 25}>{percent(d?.pe_rank ?? null, 0)}</td>
      <td>{percent(s.fcf_yield, 2)}</td>
      <td className="sc-rank" data-cheap={d?.yield_rank != null && d.yield_rank >= 75}>{percent(d?.yield_rank ?? null, 0)}</td>
      <td className="sc-status"><span data-signal={status}>{status}</span></td>
    </> : <>
      <td className="sc-score"><Score value={s.quality}/></td>
      <td className="sc-score sc-value"><Score value={s.valuation}/></td>
      <td>{percent(s.roic)}</td>
      <td>{multiple(s.ev_ebitda)}</td>
      {drop}
      <td>{percent(s.fcf_yield, 2)}</td>
      <td>{s.market_cap == null ? "—" : cap.format(s.market_cap)}</td>
    </>}
    <td className="sc-arrow"><ChevronRight size={15} aria-hidden="true"/></td>
  </tr>;
}

export default function StockScreener({onOptions}: {onOptions: (symbol: string) => void}) {
  const {data, busy, error, refresh} = useScan();
  const cache = useTabCache();
  const [state, setState] = useState(cache.screenState ?? initial);
  const [expanded, setExpanded] = useState(false);
  const { symbols, toggle, persistent } = useWatchlist();
  const [selectedSymbol, setSelectedSymbol] = useState<string>();
  const selected = data?.stocks.find(s => s.symbol === selectedSymbol);
  const panel = useRef<HTMLDivElement>(null);
  const {preset, filters, search, sector, index, sort} = state;
  const watching = preset === "watchlist";
  const finding = watching && !!search.trim();
  const longTerm = preset === "compounders" || preset === "sale" || watching;
  const columns = longTerm ? compounderColumns : valueColumns;
  const unavailable = watching && data?.stocks.length && !finding
    ? [...symbols].filter(ticker => !data.stocks.some(s => s.symbol === ticker)) : [];

  useEffect(() => { cache.screenState = state; }, [cache, state]);
  const sectors = useMemo(() => [...new Set(data?.stocks.map(s => s.sector))].sort(), [data]);
  const universe = useMemo(() => {
    const q = search.trim().toLowerCase();
    const ticker = yahooTicker(search);
    return (data?.stocks ?? []).filter(s => (!sector || s.sector === sector)
      && (!index || (index === "sp500" ? s.sp500 : s.nasdaq100))
      && (!q || s.symbol.includes(ticker) || s.name.toLowerCase().includes(q)));
  }, [data, sector, index, search]);
  const counts = useMemo(() => presetIds.map(id => {
    if (id === "watchlist") return symbols.size;
    const template = defaults(id);
    return (finding ? data?.stocks ?? [] : universe).filter(s => matches(s, template)).length;
  }), [universe, symbols, finding, data]);
  const rows = useMemo(() => {
    const matching = watching
      ? universe.filter(s => finding || symbols.has(s.symbol))
      : universe.filter(s => matches(s, filters));
    if (finding) {
      const ticker = yahooTicker(search);
      return sortStocks(matching, {key:"market_cap", asc:false})
        .sort((a, b) => Number(b.symbol === ticker) - Number(a.symbol === ticker));
    }
    return sortStocks(matching, sort);
  }, [universe, filters, sort, watching, finding, symbols, search]);
  const pages = Math.ceil(rows.length / pageSize);
  const page = Math.min(state.page, Math.max(0, pages - 1));
  const start = page * pageSize;
  const active = Object.values(filters).filter(Boolean).length;
  const update = (patch: Partial<ScreenState>) => setState(previous => ({...previous, page: 0, ...patch}));
  const selectPreset = (id: Preset) => {
    if (id !== preset || watching) {
      const reset = id === "watchlist" || watching ? {index: "", sector: "", search: ""} : {};
      update({...presetState(id), ...reset});
    }
    setExpanded(id === "custom");
  };
  const turn = (page: number) => {
    update({page});
    panel.current?.scrollIntoView?.({block: "start"});
  };
  const changeSort = (key: SortKey) => {
    const descending = ["quality", "valuation", "roic", "fcf_yield", "market_cap", "median_roic", "fcf_cagr", "yield_rank"];
    update({sort: {key, asc: key === sort.key ? !sort.asc : !descending.includes(key)}});
  };
  const placeholder = watching ? "Search all stocks to add" : "Search ticker or company";
  const count = rows.length + (rows.length === 1 ? " match" : " matches");
  const coverage = preset === "compounders"
    ? universe.filter(s => s.durability?.checks.every(c => c.passed != null)).length + " rated"
    : preset === "sale" ? counts[0] + " compounders" : (data?.total ?? 0) + " stocks";
  const keepSearch = search && (universe.length || sector || index);
  const clearFilters = () => {
    setState({...initial, ...presetState("custom"), search: keepSearch ? search : ""});
    setExpanded(false);
  };

  return <main className="screener">
    <header className="market-title-row">
      <h1>Stock screener</h1>
      <button className="market-refresh" disabled={busy} onClick={refresh} aria-label="Refresh stock screener">
        <RefreshCw size={15} aria-hidden="true"/><span>{busy ? "Scanning…" : "Refresh"}</span>
      </button>
    </header>
    {(error || data?.warning) && <p role="alert" className="market-issue">{error || data?.warning}</p>}
    {!persistent && <p className="market-issue" role="status">Browser storage is unavailable. Watchlist changes will only last for this session.</p>}
    <div className="panel sc-panel" ref={panel}>
      <div className="sc-presets" role="group" aria-label="Screen presets">
        {presetIds.map((id, i) => {
          const Icon = icons[id];
          return <button key={id} className={id === "watchlist" ? "sc-watch-tab" : undefined} aria-pressed={preset === id} onClick={() => selectPreset(id)}>
            <Icon size={16} aria-hidden="true"/>{presets[id]}
            {data?.stocks.length ? <span>{id === "custom" && preset === id ? rows.length : counts[i]}</span> : null}
          </button>;
        })}
      </div>
      <div className="sc-tools">
        <div className="sc-search">
          <Search size={16} aria-hidden="true"/>
          <input type="search" placeholder={placeholder} aria-label={placeholder}
            value={search} onChange={e => update({search: e.target.value})}/>
          {search && <button aria-label="Clear search" onClick={() => update({search: ""})}><X size={15}/></button>}
        </div>
        {watching ? <div className="sc-watch-summary" role="status">
          {finding ? count : <>{rows.filter(s => s.durability?.on_sale).length} on sale
            <span>·</span>{rows.filter(s => stockStatus(s) === "Review").length} to review</>}
        </div> : <>
          <Dropdown label="Index" hideLabel value={index} onChange={index => update({index})}
            options={[{value: "", label: "Both indexes"}, {value: "sp500", label: "S&P 500"}, {value: "ndx", label: "Nasdaq-100"}]}/>
          <Dropdown label="Sector" hideLabel value={sector} onChange={sector => update({sector})}
            options={[{value: "", label: "All sectors"}, ...sectors.map(value => ({value, label: value}))]}/>
          <button className="sc-filter" aria-expanded={expanded} aria-controls="screen-filters" onClick={() => setExpanded(!expanded)}>
            <ListFilter size={16} aria-hidden="true"/>Filters{active > 0 && <span>{active}</span>}
          </button>
          <div className="sc-summary" role="status">{data?.stocks.length ? count + " · " + coverage : ""}</div>
        </>}
      </div>
      {unavailable.length > 0 && <div className="sc-unavailable">Outside this scan
        {unavailable.map(symbol => <button key={symbol} aria-label={"Remove " + symbol + " from watchlist"}
          onClick={() => toggle(symbol)}>{symbol} <X size={13} aria-hidden="true"/></button>)}
      </div>}
      {expanded && !watching && <Criteria filters={filters} change={filters => update({
        filters, preset: "custom", sort: longTerm ? presetState("custom").sort : sort,
      })}/>}
      {rows.length ? <>
        <table className={"sc-table " + (longTerm ? "sc-long" : "sc-value-table")}>
          <caption className="sr-only">{presets[preset]} stocks. Select a company to inspect its financials.</caption>
          <thead><tr>
            {columns.map(([key, name]) => {
              const sorted = !finding && sort.key === key;
              const Arrow = sort.asc ? ArrowUp : ArrowDown;
              return <th key={key} scope="col" aria-sort={sorted ? (sort.asc ? "ascending" : "descending") : undefined}>
                <button disabled={finding} onClick={() => changeSort(key)}>
                  {sorted && <Arrow size={13} aria-hidden="true"/>}{name}
                </button>
              </th>;
            })}
            <th aria-label="Details"/>
          </tr></thead>
          <tbody>{rows.slice(start, start + pageSize).map(s =>
            <StockRow key={s.symbol} stock={s} longTerm={longTerm} open={() => setSelectedSymbol(s.symbol)}
              watched={symbols.has(s.symbol)} toggle={() => toggle(s.symbol)}/>)}</tbody>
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
        {busy ? <>
          <strong>Scanning stocks{data?.total ? " · " + data.completed + " of " + data.total : "…"}</strong>
          <progress max={data?.total || 1} value={data?.total ? data.completed : undefined}/>
          <span>The first scan takes a few minutes. You can switch tabs while it runs.</span>
        </> : watching && data?.stocks.length ? <>
          <Star aria-hidden="true" size={23}/>
          <strong>{finding ? "No matching stocks" : symbols.size ? "No saved stocks in this scan" : "Your watchlist is empty"}</strong>
          {!finding && <span>Search above or star a stock in any screen.</span>}
        </> : data?.stocks.length ? <>
          <strong>No matches for this screen</strong>
          <button onClick={clearFilters}>{keepSearch ? "Search all stocks" : "Clear all filters"}</button>
        </> : <strong>No scan available</strong>}
      </div>}
    </div>
    {selected && <StockDetail stock={selected} onClose={() => setSelectedSymbol(undefined)} onOptions={onOptions}
      watched={symbols.has(selected.symbol)} onToggleWatch={() => toggle(selected.symbol)}/>}
  </main>;
}
