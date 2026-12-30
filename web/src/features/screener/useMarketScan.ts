import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { fetchJson } from "../../lib/api";
import { hostedScreener } from "./source";
import { fields, matchesRule, type Rule, type Values } from "./catalog";
import { displayTicker } from "../../lib/ticker";
import type { Price } from "../backtest/simulate";
import { defaultSort, detailUnavailable, exactTicker, listingOrder, matchesQuote, measure, screenResults,
  type ScreenState, type Snapshot, type Stock, type StockRow } from "./screen";

type Kind = "history" | "details";
type Patch = {metrics: Values; previous?: Values; history?: number[]; retrieved?: string; eps_growth?: number | null; missing?: string[]};
type Projection = {fields: string[]; previous: boolean; series?: boolean};
type Page = {asset: string; as_of: string; items: Record<string, Patch>; throttled?: boolean;
  version?: string; next?: string | null} & Partial<Projection>;
type Update = {kind: Kind; items: Page["items"]; projection?: Projection};
const beta = ["S027", "S027.63", "S027.126"];
const performanceKeys = ["change", "drawdown", "sharpe"];

function source(key: string, bulk: Set<string>): Kind | undefined {
  if (bulk.has(key) || ["symbol", "price", "pe"].includes(key) || key.endsWith(".csv")) return;
  return fields.has(key) || key === "S075" || performanceKeys.includes(key) ? "history" : "details";
}

export function scanPlan(data: Snapshot, screen: ScreenState, columns: string[]) {
  const bulk = new Set(data.directory?.bulk);
  const all = new Set<Kind>(), viewport = new Set<Kind>();
  const required = new Set<string>(), displayed = new Set<string>();
  const daily = new Set<string>();
  const dailyRules = new Set<string>(), prior = new Set<string>();
  const requireField = (key: string, kinds: Set<Kind>) => {
    const kind = source(key, bulk);
    if (kind) kinds.add(kind);
    if (kind === "history") {
      daily.add(key);
      if (kinds === all) dailyRules.add(key);
    }
    if (kind === "details") (kinds === all ? required : displayed).add(key);
  };
  const fast: Rule[] = [];
  for (const rule of screen.rules) {
    const keys = [rule.key, ...(rule.reference ? [rule.reference] : [])];
    const cross = rule.op === "up" || rule.op === "down";
    if (cross) {
      all.add("history");
      // Even a bulk quote can need its prior daily value for a crossover.
      for (const key of keys) {
        daily.add(key);
        dailyRules.add(key);
        prior.add(key + ":prior");
      }
    }
    if (!cross && rule.op !== "show" && keys.every(k => bulk.has(k))) fast.push(rule);
    for (const key of keys) requireField(key, rule.op === "show" ? viewport : all);
  }
  for (const key of columns) requireField(key, viewport);
  requireField(screen.sort.by, all);
  const f = screen.filters;
  if (f.change || f.sharpe || f.drawdown) requireField("change", all);
  const performance = performanceKeys.some(key => daily.has(key));
  // The other Beta periods are prefetched, never requirements for this scan.
  const historyFields = [...(all.has("history") ? dailyRules : daily), ...prior]
    .map(key => performanceKeys.includes(key) ? "history" : key);
  if (beta.some(key => daily.has(key))) for (const key of beta) daily.add(key);
  const hosted = hostedScreener();
  // Hosted performance needs only the adjusted closes and any explicit
  // comparison fields. Don't transfer every technical for every listing.
  if (hosted && performance) for (const key of performanceKeys) daily.delete(key);
  const projection: Projection | undefined = daily.size <= 48 && (performance ? hosted : daily.size > 0)
    ? {fields: [...daily].sort(), previous: !!prior.size, ...(performance && {series: true})} : undefined;
  if (f.growth) requireField("growth", all);
  const query = f.search.trim().toLowerCase();
  const order = source(screen.sort.by, bulk) ? defaultSort(data.asset ?? "stock") : screen.sort;
  // The directory order is fixed within a snapshot. Recheck only replaced rows
  // against fast filters, since details can fill missing cap, assets or P/E.
  const compare = listingOrder(order, query);
  const orderByIndex = all.size && !hosted ? data.rows.map((_, i) => i)
    .sort((a,b) => compare(data.rows[a], data.rows[b])) : [];
  const known = new WeakMap<Stock, boolean>();
  const matches = (r: Stock) => {
    if (query && ![r.symbol, r.listed_symbol, displayTicker(r.symbol), r.name].join(" ").toLowerCase().includes(query)) return false;
    if (f.sector && f.sector !== r.sector) return false;
    return matchesQuote(r, f) && fast.every(rule => matchesRule(r, rule));
  };
  const candidates = (rows: Stock[]) => {
    const symbols = [];
    for (const i of orderByIndex) {
      const row = rows[i];
      if (!known.has(row)) known.set(row, matches(row));
      if (known.get(row)) symbols.push(row.symbol);
    }
    return symbols;
  };
  const jobs = [...new Set([...all, ...viewport])].map(kind => ({
    kind, visibleOnly: !all.has(kind),
    projection: kind === "history" ? projection : undefined,
    required: kind === "details" ? [...(all.has(kind) ? required : displayed)] : historyFields,
    filtersRows: fast.length < screen.rules.filter(rule => rule.op !== "show").length,
  }));
  return {jobs, candidates};
}

function apply(row: Stock, base: Stock, patch: Patch, priorDetails?: Patch): Stock {
  const metrics = {...row.metrics};
  // An enrichment is one observation. Don't carry obsolete fields forward under
  // its replacement's timestamp, or replace prices locked by the directory.
  if (priorDetails) {
    for (const key of Object.keys(priorDetails.metrics)) {
      if (base.metrics?.[key] == null) delete metrics[key];
    }
  }
  for (const [key, value] of Object.entries(patch.metrics)) {
    if (base.metrics?.[key] == null && !patch.missing?.includes(key)) metrics[key] = value;
  }
  return {...row, metrics, previous: {...row.previous, ...patch.previous},
    price: row.price ?? (typeof metrics.S038 === "number" ? metrics.S038 : null),
    pe: base.pe ?? (typeof metrics.S168 === "number" ? metrics.S168 : null),
    eps_growth: base.eps_growth ?? patch.eps_growth ?? (priorDetails ? null : row.eps_growth),
    history: patch.missing?.includes("history") ? row.history : patch.history ?? row.history,
    retrieved: patch.retrieved ?? row.retrieved};
}

type Job = ReturnType<typeof scanPlan>["jobs"][number];
const pageSize = 15;
const partialMessage = "Partial results. Some listings could not be checked.";
const throttleMessage = "Data provider rate limit reached. Some listings are unchecked. Retry later.";

// Keep successful work across tab switches. A refresh supplies a new validated
// snapshot and cannot inherit prices or results from the previous directory.
class MarketCache {
  private checked = {history: new Map<string, Patch>(), details: new Map<string, Patch>()};
  // Null is a checked result. A compact Beta read must never mark RSI, a
  // previous observation, or the complete price series as checked.
  private projected = new Map<string, Set<string>>();
  private restored = new Map<string, number>();
  private listeners = new Set<() => void>();
  private base: Stock[];
  private snapshot: Snapshot | undefined;
  constructor(snapshot?: Snapshot) {
    this.snapshot = snapshot;
    this.base = snapshot?.rows ?? [];
  }
  read = () => this.snapshot;
  subscribe = (notify: () => void) => {
    this.listeners.add(notify);
    return () => { this.listeners.delete(notify); };
  };

  has(job: Job, symbol: string) {
    const patch = this.checked[job.kind].get(symbol);
    if (patch && complete(job, patch)) return true;
    const pick = job.projection;
    return !!pick && pick.fields.every(key => this.projected.get(pick.previous ? key + ":prior" : key)?.has(symbol));
  }

  needsIndex({kind, projection}: Job) {
    const now = Date.now();
    const fresh = (key: string) => (this.restored.get(key) ?? 0) > now;
    return !fresh(kind) && (!projection || (projection.series && !fresh("series")) ||
      projection.fields.some(key => !fresh(projection.previous ? key + ":prior" : key)));
  }

  indexRead({kind, projection}: Job, failed: boolean) {
    // Pick up new batches published by the after-close job during a long scan.
    const until = Date.now() + (failed ? 30_000 : 90_000);
    if (projection?.series) this.restored.set("series", until);
    if (!projection) this.restored.set(kind, until);
    else for (const key of projection.fields) {
      this.restored.set(key, until);
      if (projection.previous) this.restored.set(key + ":prior", until);
    }
  }

  publish(pages: Update[]) {
    if (!this.snapshot || !pages.length) return;
    for (const {projection, items} of pages) {
      if (!projection) continue;
      const symbols = Object.keys(items);
      for (const key of projection.fields) {
        for (const name of projection.previous ? [key, key + ":prior"] : [key]) {
          const checked = this.projected.get(name) ?? new Set<string>();
          for (const symbol of symbols) checked.add(symbol);
          this.projected.set(name, checked);
        }
      }
    }
    const rows = this.snapshot.rows.map((row, i) => {
      for (const {kind, items, projection} of pages) {
        const patch = items[row.symbol];
        if (!patch) continue;
        const prior = kind === "details" ? this.checked.details.get(row.symbol) : undefined;
        if (prior?.retrieved && patch.retrieved && Date.parse(prior.retrieved) > Date.parse(patch.retrieved)) continue;
        if (!projection) this.checked[kind].set(row.symbol, patch);
        row = apply(row, this.base[i], patch, prior);
      }
      return row;
    });
    this.snapshot = {...this.snapshot, rows};
    for (const notify of this.listeners) notify();
  }
}

const pools = new WeakMap<Snapshot, MarketCache>();
function cacheFor(data?: Snapshot) {
  if (!data?.directory) return new MarketCache(data);
  const cached = pools.get(data);
  if (cached) return cached;
  const pool = new MarketCache(data);
  pools.set(data, pool);
  return pool;
}

function complete(job: Job, patch: Patch) {
  if (job.kind === "history") return !patch.missing?.some(key => job.required.includes(key));
  return !patch.missing?.length || !job.required.some(key =>
    (key === "growth" ? patch.eps_growth : patch.metrics[key]) == null && detailUnavailable(key, patch.missing));
}

async function fetchPage(data: Snapshot, job: Job, signal: AbortSignal, symbols?: string[]) {
  const {kind, projection} = job;
  const params = new URLSearchParams({asset: data.asset!, as_of: data.as_of, kind});
  const hosted = hostedScreener();
  const version = data.directory?.version;
  if (hosted) {
    if (!version || symbols) throw new Error("Published screener data unavailable. Refresh to retry.");
    params.set("version", version);
  }
  if (symbols) params.set("symbols", symbols.join(","));
  else if (projection) {
    if (projection.fields.length) params.set("fields", projection.fields.join(","));
    if (projection.series) params.set("series", "true");
    if (projection.previous) params.set("previous", "true");
  }
  const route = symbols ? "market-page" : "market-cache";
  const cursors = new Set<string>();
  const items: Page["items"] = Object.create(null);
  for (;;) {
    const page = await fetchJson<Page>("/api/screener/" + route + "?" + params, signal);
    signal.throwIfAborted();
    if (page.as_of !== data.as_of || page.asset !== data.asset || !page.items || (hosted && page.version !== version)) {
      throw new Error("Market snapshot changed. Refresh to retry.");
    }
    const missingFields = hosted && projection?.fields.length && !page.fields;
    const badSeries = hosted && !!page.series !== !!projection?.series;
    if (missingFields || badSeries || (page.fields && (symbols || !projection || page.previous !== projection.previous ||
        projection.fields.some(key => !page.fields!.includes(key))))) {
      throw new Error("Screener fields changed. Refresh to retry.");
    }
    if (!hosted) return page;
    Object.assign(items, page.items);
    if (page.next == null) return {...page, items};
    if (!page.next || cursors.has(page.next)) throw new Error("Invalid screener page. Refresh to retry.");
    cursors.add(page.next);
    params.set("after", page.next);
  }
}

// Look up the entire directory before requesting any missing histories.
async function restore(pool: MarketCache, jobs: Job[], signal: AbortSignal) {
  const data = pool.read()!;
  const cold = jobs.filter(job => pool.needsIndex(job));
  const pages = await Promise.all(cold.map(async job => {
    try {
      const page = await fetchPage(data, job, signal);
      return {job, items: page.items};
    } catch (error) {
      signal.throwIfAborted();
      if (hostedScreener()) throw error;
      return {job, items: undefined};
    }
  }));
  signal.throwIfAborted();
  for (const {job, items} of pages) pool.indexRead(job, !items);
  pool.publish(pages.map(({job, items}) => ({kind: job.kind, projection: job.projection, items: items ?? {}})));
}

// Fetch all required kinds for the same group before advancing to new
// symbols. Retry only omissions and failures relevant to active filters.
async function fetchGroup(pool: MarketCache, jobs: Job[], group: string[], signal: AbortSignal) {
  const pages: Update[] = [];
  for (const job of jobs) {
    let remaining = group.filter(symbol => !pool.has(job, symbol));
    for (let attempt = 0; attempt < (job.visibleOnly ? 1 : 2) && remaining.length; attempt++) {
      const {items, throttled} = await fetchPage(pool.read()!, job, signal, remaining);
      pages.push({kind: job.kind, items});
      if (throttled) return {pages, throttled};
      remaining = remaining.filter(symbol => !items[symbol] || !complete(job, items[symbol]));
    }
  }
  signal.throwIfAborted();
  return {pages, throttled: false};
}

function useVisiblePages(pool: MarketCache, jobs: Job[], visibleKey: string, limited: boolean,
    stop: (pool: MarketCache) => void) {
  const [warning, setWarning] = useState("");
  useEffect(() => {
    setWarning("");
    if (limited || !jobs.length || !visibleKey) return;
    const controller = new AbortController();
    const {signal} = controller;
    const task = async () => {
      // A technical column can use the same compact query as a filter. Only
      // fetch missing charts for visible rows when the index cannot supply them.
      if (pool.read()?.directory?.indexed) {
        const compact = jobs.filter(job => job.projection && pool.needsIndex(job));
        if (compact.length) await restore(pool, compact, signal);
      }
      const visible = visibleKey.split(",").filter(symbol => !jobs.every(job => pool.has(job, symbol)));
      for (let i = 0; i < visible.length; i += pageSize) {
        const {pages, throttled} = await fetchGroup(pool, jobs, visible.slice(i, i + pageSize), signal);
        signal.throwIfAborted();
        pool.publish(pages);
        if (throttled) { stop(pool); return; }
      }
    };
    const timer = window.setTimeout(() => {
      void task().catch(error => { if (!signal.aborted) setWarning(error.message); });
    }, 250);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [pool, jobs, visibleKey, limited, stop]);
  return warning;
}

type Failure = {jobs: Job[]; message: string; symbols: Set<string>; stop: boolean};

export function useMarketScan(data: Snapshot | undefined, screen: ScreenState, columns: string[], rates: Price[] | undefined) {
  const hosted = hostedScreener();
  const pool = useMemo(() => cacheFor(data), [data]);
  const snapshot = useSyncExternalStore(pool.subscribe, pool.read);
  const columnKey = columns.join(",");
  const plan = useMemo(() => data?.directory ? scanPlan(data, screen, columnKey.split(",")) : undefined,
    [data, screen, columnKey]);
  // A published snapshot is finite. Read its selected fields once, including
  // display-only columns, and leave any unpublished values missing.
  const full = useMemo(() => plan?.jobs.filter(job => hosted || !job.visibleOnly) ?? [], [plan, hosted]);
  const visible = useMemo(() => hosted ? [] : plan?.jobs.filter(job => job.visibleOnly) ?? [], [plan, hosted]);
  const [visibleKey, setVisibleKey] = useState("");
  // Sort and rule edits rebuild jobs. Only a deliberate retry or new snapshot
  // should restart provider requests after a rate limit.
  const [limitedPool, setLimitedPool] = useState<MarketCache>();
  const limited = limitedPool === pool;
  const displayWarning = useVisiblePages(pool, visible, visibleKey, limited, setLimitedPool);
  const [pausedPool, setPausedPool] = useState<MarketCache>();
  const [failure, setFailure] = useState<Failure>();
  const failed = failure?.jobs === full ? failure : undefined;
  const {filters, period, rules, sort} = screen;
  // A page only replaces its own rows. Reuse measured rows for the other
  // listings and skip returns and Sharpe entirely for ordinary metric filters.
  const performance = !data?.directory || !!(filters.change || filters.sharpe || filters.drawdown)
    || performanceKeys.some(key => key === sort.by || columns.includes(key));
  const measured = useMemo(() => new WeakMap<Stock, StockRow>(), [data, period, rates, performance]);
  const stocks = useMemo(() => {
    if (!snapshot) return [];
    const fresh = snapshot.rows.filter(row => !measured.has(row));
    const values = measure({...snapshot, rows: fresh}, period, rates ?? [], performance);
    fresh.forEach((row, i) => measured.set(row, values[i]));
    return snapshot.rows.map(row => measured.get(row)!);
  }, [snapshot, period, rates, performance, measured]);
  const coverage = useMemo(() => {
    const ready = new Set<string>(), pending: string[] = [];
    const symbols = snapshot && plan ? plan.candidates(snapshot.rows) : [];
    for (const symbol of symbols) {
      if (full.every(job => pool.has(job, symbol))) ready.add(symbol);
      else if (!failed?.symbols.has(symbol)) pending.push(symbol);
    }
    return {ready, pending, symbols};
  }, [full, plan, pool, snapshot, failed]);
  const {ready, pending, symbols} = coverage;
  const total = symbols.length;
  const results = useMemo(() => {
    // Until the active sort or condition is available, a listing is unchecked.
    // Never count these rows as missing, or rank them alongside checked rows.
    const eligible = full.length && ready.size < total
      ? stocks.filter(row => ready.has(row.symbol)) : stocks;
    return screenResults(eligible, filters, sort, rules, !hosted && full[0]?.filtersRows ? ready : undefined);
  }, [stocks, filters, sort, rules, full, ready, total, hosted]);

  // Filtering and sorting run to completion regardless of the table's scroll position.
  const paused = pausedPool === pool;
  const more = !!pending.length && !paused && !failed?.stop;
  const hydrate = (hosted ? !failed : !!data?.directory?.indexed && more) && full.some(job => pool.needsIndex(job));
  const busy = hydrate || (!hosted && more && !limited);
  const query = filters.search.trim().toLowerCase();
  const exact = busy && query && pending[0] === symbols[0] &&
    data?.rows.some(row => row.symbol === pending[0] && exactTicker(row, query));
  const batch = busy && !hydrate ? pending.slice(0, exact ? 1 : pageSize).join(",") : "";
  const lastJobs = useRef<Job[] | undefined>(undefined);
  useEffect(() => {
    if (!busy) return;
    const controller = new AbortController();
    const {signal} = controller;
    const task = async () => {
      lastJobs.current = full;
      if (hydrate) return restore(pool, full, signal);
      const group = batch.split(",");
      const {pages, throttled} = await fetchGroup(pool, full, group, signal);
      signal.throwIfAborted();
      // Publish the batch and its retry state together. A subscription update
      // can advance this effect to the next batch before an awaited continuation.
      pool.publish(pages);
      const omitted = group.filter(symbol => !full.every(job => pool.has(job, symbol)));
      if (throttled) setLimitedPool(pool);
      else if (omitted.length) {
        const symbols = new Set([...(failed?.symbols ?? []), ...omitted]);
        setFailure({jobs: full, message: partialMessage, symbols,
          stop: omitted.length === group.length && symbols.size >= pageSize * 2});
      }
    };
    const timer = window.setTimeout(() => {
      void task().catch(error => {
        if (!signal.aborted) setFailure({jobs: full, message: error.message, symbols: new Set(), stop: true});
      });
    }, lastJobs.current === full || hydrate ? 0 : 180);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [pool, full, busy, hydrate, batch, failed]);

  const throttled = limited && (ready.size < total || visible.length > 0);
  return {snapshot, stocks, ...results, pending: busy, total, checked: ready.size,
    paused, togglePause: () => setPausedPool(paused ? undefined : pool),
    retry: () => {setFailure(undefined); setLimitedPool(undefined);},
    warning: throttled ? throttleMessage : failed?.message || displayWarning, throttled,
    partial: throttled || !!failed, setVisibleKey, needsVisible: !!visible.length};
}
