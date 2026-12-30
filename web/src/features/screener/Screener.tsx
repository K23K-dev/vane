import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ChevronDown, Plus, RefreshCw, Undo2, Redo2, Expand, Shrink, Table2, X, Check } from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { LoadingRows } from "../../components/Loading";
import { formatDate } from "../../lib/format";
import { useTabCache } from "../../lib/tabCache";
import Results from "./Results";
import { MarketMenu } from "./ScreenTools";
import { Menu } from "./Flyout";
import { favorites } from "./favorites";
import RuleBuilder from "./RuleBuilder";
import { metricValue, ruleLabel, type Rule } from "./catalog";
import {
  columnLabel, defaultSort, periods, screenStocks, sortValue, viewsFor, visibleColumns,
  type ScreenState, type Asset, type Column, type Filters, type View,
} from "./screen";
import { useMarketScan } from "./useMarketScan";
import { useScreener } from "./useScreener";
import { hostedScreener } from "./source";
import "./Screener.css";
import "./Workspace.css";
import "./Toolbar.css";

function BondNote({view, fund, filing}: {view: View; fund: boolean; filing?: string}) {
  const hosted = hostedScreener();
  if (hosted && fund) {
    const source = filing && /^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/\d+\/\d+\/primary_doc\.xml$/.test(filing)
      ? <a href={filing} target="_blank" rel="noopener noreferrer">SEC Form N-PORT</a> : "SEC Form N-PORT";
    return <p className="history-note">{source} · Historical holdings. Value per $100 reflects the fund’s valuation on the reporting date. Vane assigns holding IDs.</p>;
  }
  if (fund) return <p className="history-note">{view === "Call terms"
    ? "Selected issues only. Open the source to review terms at issuance. Later amendments and releases may apply."
    : "Fund-reported values. Holding IDs are local to Vane. No live quotes or CUSIPs."}</p>;
  if (view === "Terms" && !hosted) return null;
  const notes: Record<string,string> = {
    Terms: "U.S. Treasury Fiscal Data · Outstanding balances use the monthly balance date shown for each issue.",
    Survey: "Dated Treasury survey per $100. Offers are inferred from the midpoint and bid. No live quotes.",
    Auctions: "Auction prices per $100 and yields at the last settled auction for each issue.",
  };
  if (hosted) notes.Risk = "Historical Treasury buybacks. Spreads use Federal Reserve Board reference rates on the buyback date.";
  return <p className="history-note">{notes[view] ?? "Historical buyback observations only. Each issue has its own transaction date."}</p>;
}

export default function Screener() {
  const cache = useTabCache();
  const [asset, setAsset] = useState<Asset>(cache.screenerAsset ?? "stock");
  return <Dashboard key={asset} asset={asset} onAsset={next => {cache.screenerAsset = next; setAsset(next);}}/>;
}

function Dashboard({ asset, onAsset }: {asset: Asset; onAsset: (asset: Asset) => void}) {
  const hosted = hostedScreener();
  const { screen, setScreen: replaceScreen, data: source, rates, loading, error, refresh, progress, scope, chooseScope, memberships } = useScreener(asset);
  const { filters, period, sort, rules, view } = screen;
  const etf = asset === "etf";
  const bond = asset === "bond";
  const fund = bond && !!scope;
  const noun = fund ? scope + " holdings" : bond ? "Treasuries" : etf ? "ETFs" : "stocks";
  const search = fund ? "Search issuer or holding ID" : bond ? "Search CUSIP or Treasury" : etf ? "Search ticker or fund" : "Search ticker or company";
  // Check the entire published bond list once, before applying search or filters.
  // Local feeds and hosted equity screens can still add values after first render.
  const publishedFields = useMemo(() => {
    if (!hosted || !bond) return;
    const available = new Set<string>();
    for (const row of source?.rows ?? []) {
      for (const key of Object.keys(row.metrics ?? {})) {
        if (!available.has(key) && metricValue(row, key) != null) available.add(key);
      }
    }
    return available;
  }, [hosted, bond, source]);
  const views = viewsFor(asset, scope, publishedFields);
  const columns = useMemo(() => visibleColumns(asset, view, rules, scope, !!source?.directory, publishedFields),
    [asset, view, rules, scope, source?.directory, publishedFields]);
  const scan = useMarketScan(source, screen, columns, rates);
  const {snapshot: data, stocks, rows, missing, incomplete} = scan;
  const [editing, setEditing] = useState<{index: number; anchor: HTMLElement; column?: boolean} | null>(null);
  const [wide, setWide] = useState(false);
  const [past, setPast] = useState<ScreenState[]>([]);
  const [future, setFuture] = useState<ScreenState[]>([]);
  const addButton = useRef<HTMLButtonElement>(null);
  const screens = favorites(asset, scope, publishedFields);
  const titles = Object.keys(screens);
  const title = screen.title || titles[0];
  function setScreen(next: ScreenState) {
    if (JSON.stringify(next) === JSON.stringify(screen)) return;
    setPast(prev => [...prev.slice(-29), screen]);
    setFuture([]);
    replaceScreen(next);
  }
  function travel(forward: boolean) {
    const next = (forward ? future : past).at(-1);
    if (!next) return;
    setPast(forward ? [...past, screen] : past.slice(0, -1));
    setFuture(forward ? future.slice(0, -1) : [...future, screen]);
    replaceScreen(next);
  }
  function switchList(next: string) {
    if (scope !== next) {
      setPast([]); setFuture([]);
      chooseScope(next);
    }
  }
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !editing && !document.querySelector('.screener [role="dialog"],.screener dialog[open]')) setWide(false);
      if (e.shiftKey && e.key.toLowerCase() === "f" && !e.ctrlKey && !e.metaKey && !e.altKey &&
          !(e.target instanceof HTMLElement && e.target.closest('input,textarea,select,[role="dialog"],dialog'))) {
        addButton.current?.click();
        e.preventDefault();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [editing]);
  const checking = loading || scan.pending;
  const partial = !checking && incomplete;
  const unfinished = scan.checked < scan.total;
  const showMissing = !checking && !unfinished && !scan.partial && !incomplete && missing > 0;
  const sortMissing = useMemo(() => hosted && !checking && !scan.partial
    ? rows.filter(row => sortValue(row, sort.by) == null).length : 0, [hosted, checking, scan.partial, sort, rows]);

  function filter(patch: Partial<Filters>) {
    if (Object.entries(patch).every(([key,value]) => filters[key as keyof Filters] === value)) return;
    setScreen({...screen, filters: {...filters, ...patch}});
  }
  function configure(next: Rule[], nextView: View = view, nextFilters: Filters = filters) {
    const visible = visibleColumns(asset, nextView, next, scope, !!data?.directory, publishedFields);
    const primary = views[nextView]?.[0];
    const resetSort = view !== nextView && (nextView === "Performance" ||
      ["Call terms", "Survey"].includes(nextView));
    const fallback = defaultSort(asset);
    const nextSort = resetSort && primary ? {by: primary, ascending:false}
      : visible.includes(sort.by) ? sort : visible.includes(fallback.by) ? fallback
      : {by: visible[1] ?? "symbol", ascending: false};
    setScreen({...screen, filters: nextFilters, rules: next, view: nextView, sort: nextSort});
    setEditing(null);
  }
  function sortBy(by: Column) {
    const ascending = sort.by === by ? !sort.ascending : by === "symbol" || by === "pe" || by === "price";
    setScreen({...screen, sort: {by, ascending}});
  }

  const tabs = Object.keys(views);
  const pickScreen = (name: string) => setScreen(screens[name]);
  const isDirty = rules.length > 0 || !!filters.search || title !== titles[0];
  function reset() {pickScreen(titles[0]); setEditing(null);}
  const tableViews = [tabs[0], "Performance", "Technicals", ...(etf ? ["Fund","Distributions"] : ["Forecasts","Valuation","Dividends"])];
  const mainTabs = bond ? tabs : tableViews.filter(name => tabs.includes(name));
  const rest = tabs.filter(name => !mainTabs.includes(name));
  const layout = "screener tv-screen" + (bond ? " bonds" : "") + (wide ? " tv-wide" : "");
  const assetLabel = bond ? "Bond Screener" : etf ? "ETF Screener" : "Stock Screener";
  return <main className={layout}>
    <div className="tv-top">
      <h1><Menu label={assetLabel} trigger={<>{assetLabel}<ChevronDown size={14}/></>}>
        {close => <>{(["stock","etf","bond"] as const).map((key,i) =>
          <button key={key} aria-pressed={asset === key} onClick={() => {close(); onAsset(key);}}>
            {["Stocks", "ETFs", "Bonds"][i]}{asset === key && <Check size={15}/>}
          </button>)}</>}
      </Menu></h1>
      <div className="tv-heading">
        <h2 className="tv-title">{title}</h2>
        <div className="tv-history">
          <button title="Undo last action" aria-label="Undo last action" disabled={!past.length} onClick={() => travel(false)}><Undo2 size={16}/></button>
          <button title="Redo last action" aria-label="Redo last action" disabled={!future.length} onClick={() => travel(true)}><Redo2 size={16}/></button>
        </div>
      </div>
      <div className="tv-favorite" role="group" aria-label="Favorite screens">
        {titles.slice(0,5).map(name => <button key={name} aria-pressed={title === name} onClick={() => pickScreen(name)}>{name}</button>)}
        {titles.length > 5 && <Menu label="More screens" trigger={<>More<ChevronDown size={14}/></>}>
          {close => <>{titles.slice(5).map(name => <button key={name} aria-pressed={title === name} onClick={() => {pickScreen(name); close();}}>{name}</button>)}</>}
        </Menu>}
      </div>
      <section className="tv-filters" aria-label="Screener controls">
        <MarketMenu asset={asset} scope={scope} chooseScope={switchList} memberships={memberships}/>
        {hosted && data && <span className="tv-snapshot">{fund ? "Holdings" : bond ? "As of" : "Close"} · {formatDate(data.as_of)}</span>}
        <i/>
        {rules.map((rule, i) => <div className="tv-chip" key={i}>
          <button title="Edit filter" onClick={e => setEditing({index:i,anchor:e.currentTarget})}>{ruleLabel(rule)}</button>
          <button aria-label={"Remove " + ruleLabel(rule)} onClick={() => configure(rules.filter((_, j) => i !== j))}><X size={14}/></button>
        </div>)}
        <button className="tv-bordered tv-add" ref={addButton} aria-label="Add filter" title="Add filter (Shift+F)"
          disabled={!data} onClick={e => setEditing(editing ? null : {index:rules.length,anchor:e.currentTarget})}>
          <Plus size={20} strokeWidth={1.45}/>Add filter
        </button>
        {isDirty && <button className="tv-reset" onClick={reset}>Reset</button>}
      </section>
      {editing && <RuleBuilder asset={asset} scope={scope} bulk={data?.directory?.bulk} publishedFields={publishedFields}
        anchor={editing.anchor} columnOnly={editing.column}
        original={rules[editing.index]} onClose={() => setEditing(null)}
        rows={editing.index === rules.length ? rows : screenStocks(stocks, filters, sort, rules.filter((_, i) => i !== editing.index))}
        onApply={rule => {const next = [...rules]; next[editing.index] = rule; configure(next);}}/>}
      <div className="tv-display">
        <Menu label="Table settings" className="tv-table-menu" trigger={<><Table2 size={19}/>Table<ChevronDown size={14}/></>}>
          {close => <>
            <button onClick={e => {const anchor = e.currentTarget.closest("main")!.querySelector<HTMLElement>(".tv-table-menu")!;
              close();setEditing({index:rules.length,anchor,column:true});}}> <Plus size={16}/>Add column</button>
            {tabs.map(name => <button key={name} aria-pressed={view===name} onClick={() => {configure(rules,name);close();}}>{name}</button>)}
          </>}
        </Menu>
        <i/>
        <div className="tv-views" role="group" aria-label="Columns">
          {mainTabs.map(name => <button key={name} aria-pressed={name === view} onClick={() => configure(rules,name)}>{name}</button>)}
          {rest.length > 0 && <Menu label="More columns" trigger={<>{rest.includes(view) ? view : "More"}<ChevronDown size={14}/></>}>
            {close => <>{rest.map(name => <button key={name} aria-pressed={name===view} onClick={() => {configure(rules,name);close();}}>{name}</button>)}</>}
          </Menu>}
        </div>
        {view === "Performance" && <div className="stock-period" role="group" aria-label="Lookback">
          {periods.map(months => <button key={months} aria-pressed={period === months}
            onClick={() => setScreen({...screen, period:months})}>{months}M</button>)}
        </div>}
        <div className="tv-side">
          <button className="tv-bordered" aria-label="Refresh" title={"Refresh " + noun} disabled={loading} onClick={refresh}><RefreshCw size={17}/></button>
          <button className="tv-bordered" aria-label={wide ? "Exit full screen" : "Full screen"} onClick={() => setWide(!wide)}>
            {wide ? <Shrink size={16}/> : <Expand size={16}/>}</button>
        </div>
      </div>
      {(progress || unfinished || scan.warning || partial || showMissing || sortMissing > 0 || (hosted && scan.pending)) && <div className="tv-status">
        {progress && <span role="status">{progress}</span>}
        {hosted && scan.pending && <span role="status">Loading published values…</span>}
        {unfinished && !loading && <>
          <span>{scan.checked.toLocaleString("en-US")} of {scan.total.toLocaleString("en-US")} {noun} checked</span>
          {scan.pending || scan.paused
            ? <button onClick={scan.togglePause}>{scan.paused ? "Resume" : "Pause"}</button>
            : <button onClick={scan.retry}>Retry unchecked</button>}
        </>}
        {scan.throttled && !unfinished && <button onClick={scan.retry}>Retry unchecked</button>}
        {scan.warning && <span role="alert">{scan.warning}</span>}
        {partial && <span role="alert">Partial results. Some listings could not be checked. Refresh to retry.</span>}
        {showMissing && <span>{missing.toLocaleString("en-US")} {hosted ? "excluded for missing data" : "missing data"}</span>}
        {sortMissing > 0 && <span>{sortMissing === rows.length ? "No published values for " + columnLabel(sort.by, asset) :
          sortMissing.toLocaleString("en-US") + " without " + columnLabel(sort.by, asset) + " shown last"}</span>}
      </div>}
    </div>
    {error && <p className="stock-notice" role="alert">{error} {data && "Showing the previous snapshot."}</p>}
    {!data && loading && <div className="panel"><LoadingRows label={"Loading " + noun + "…"} rows={9}/></div>}
    {data && <>
      {data.stale && <p className="stock-notice" role="status">Latest data unavailable. Showing a cached snapshot.</p>}
      {data.warnings?.length ? <p className="stock-notice" role="status">{data.warnings.join(" ")}</p>
        : stocks.length < data.universe_size && <p className="stock-notice" role="status">
          {bond ? "Showing" : "Price history is available for"} {stocks.length} of {data.universe_size} {noun}.
        </p>}
      {!data.asset && stocks.every(row => !row.metrics) && <p className="stock-notice" role="status">
        Restart Vane to load daily filters and ETF data.
      </p>}
      {!!data.omitted?.length && <details className="screen-omitted"><summary>Omitted tickers ({data.omitted.length})</summary>
        {data.omitted.join(", ")}</details>}
      {!bond && !data.directory && rates && stocks.every(stock => stock.sharpe == null) && <p className="stock-notice" role="status">
        Sharpe is unavailable for this window. Check Treasury coverage or try refreshing.
      </p>}
      {bond && <BondNote view={view} fund={fund} filing={data.source_url}/>}
      <div className="stock-mobile-sort">
        <input type="search" aria-label={search} placeholder={search} value={filters.search} onChange={e => filter({search:e.target.value})}/>
        <Dropdown label="Sort by" inline value={sort.by} options={columns.map(value => ({value, label: columnLabel(value, asset)}))} onChange={sortBy}/>
        <button type="button" className="stock-control" aria-label={sort.ascending ? "Sort descending" : "Sort ascending"}
          onClick={() => sortBy(sort.by)}>{sort.ascending ? <ArrowUp size={16}/> : <ArrowDown size={16}/>}</button>
      </div>
      <Results rows={rows} resetKey={screen} onVisible={scan.needsVisible ? scan.setVisibleKey : undefined}
        partial={unfinished || scan.partial || (hosted && scan.pending)} busy={scan.pending}
        sort={sort} onSort={sortBy} period={period}
        columns={columns} asset={asset} holdings={fund} search={filters.search} onSearch={search => filter({search})}
        addColumn={anchor => setEditing({index:rules.length, anchor, column:true})}/>
      {!rows.length && <div className="panel stock-empty">
        {checking ? "Loading matches…" : memberships && scope && !stocks.length ? "Index membership unavailable. Choose US stocks."
          : unfinished || scan.partial || partial
          ? "No matches in the checked results." : "No " + noun + " match these filters."}
      </div>}
    </>}
  </main>;
}
