import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { fetchJson } from "../../lib/api";
import { fields, matchesRule, type Rule, type Values } from "./catalog";
import { displayTicker } from "../../lib/ticker";
import type { Price } from "../backtest/simulate";
import { batchSize, defaultSort, detailUnavailable, exactTicker, listingOrder, measure, screenResults,
  type ScreenState, type Snapshot, type Stock } from "./screen";

type Kind = "history" | "details";
type Patch = {metrics: Values; previous?: Values; history?: number[]; retrieved?: string; eps_growth?: number | null; missing?: string[]};
type Page = {asset: string; as_of: string; items: Record<string, Patch>};

function source(key: string, bulk: Set<string>): Kind | undefined {
  if (bulk.has(key) || ["symbol", "price", "pe"].includes(key) || key.endsWith(".csv")) return;
  return fields.has(key) || ["S075", "change", "drawdown", "sharpe"].includes(key) ? "history" : "details";
}

export function scanPlan(data: Snapshot, screen: ScreenState, columns: string[], visible: string[]) {
  const bulk = new Set(data.directory?.bulk);
  const all = new Set<Kind>(), viewport = new Set<Kind>();
  const required = new Set<string>(), displayed = new Set<string>();
  const requireField = (key: string, kinds: Set<Kind>) => {
    const kind = source(key, bulk);
    if (kind) kinds.add(kind);
    if (kind === "details") (kinds === all ? required : displayed).add(key);
  };
  const fast: Rule[] = [];
  for (const rule of screen.rules) {
    const keys = [rule.key, ...(rule.reference ? [rule.reference] : [])];
    const cross = rule.op === "up" || rule.op === "down";
    if (cross) all.add("history");
    if (!cross && rule.op !== "show" && keys.every(k => bulk.has(k))) fast.push(rule);
    for (const key of keys) requireField(key, rule.op === "show" ? viewport : all);
  }
  for (const key of columns) requireField(key, viewport);
  requireField(screen.sort.by, all);
  const f = screen.filters;
  if (f.change || f.sharpe || f.drawdown) all.add("history");
  if (f.growth) requireField("growth", all);
  const query = f.search.trim().toLowerCase();
  const order = source(screen.sort.by, bulk) ? defaultSort(data.asset ?? "stock") : screen.sort;
  const candidates = all.size ? data.rows.filter(r => {
    if (query && ![r.symbol, r.listed_symbol, displayTicker(r.symbol), r.name].join(" ").toLowerCase().includes(query)) return false;
    if (f.sector && f.sector !== r.sector) return false;
    if (f.price && (r.price == null || Number(r.price.toFixed(2)) > Number(f.price))) return false;
    if (f.pe && (r.pe == null || Number(r.pe.toFixed(1)) > Number(f.pe))) return false;
    return fast.every(rule => matchesRule(r, rule));
  }).sort(listingOrder(order, query))
    .map(r => r.symbol) : [];
  return [...new Set([...all, ...viewport])].map(kind => ({
    kind, symbols: all.has(kind) ? candidates : visible, visibleOnly: !all.has(kind),
    required: kind === "details" ? [...(all.has(kind) ? required : displayed)] : [],
    filtersRows: fast.length < screen.rules.filter(rule => rule.op !== "show").length,
  }));
}

function apply(row: Stock, patch: Patch): Stock {
  const metrics = {...row.metrics};
  for (const [key, value] of Object.entries(patch.metrics)) {
    // Keep the original exchange, bulk quote and other values stable while the scan runs.
    if (value != null && metrics[key] == null) metrics[key] = value;
  }
  return {...row, metrics, previous: {...row.previous, ...patch.previous},
    price: row.price ?? (typeof metrics.S038 === "number" ? metrics.S038 : null),
    eps_growth: row.eps_growth ?? patch.eps_growth ?? null,
    history: patch.history ?? row.history, retrieved: patch.retrieved ?? row.retrieved};
}

type Job = ReturnType<typeof scanPlan>[number];
const pageSize = 15;
const partialMessage = "Partial results. Some listings could not be checked. Refresh to retry.";

// Keep successful work across tab switches. A refresh supplies a new validated
// snapshot and cannot inherit prices or results from the previous directory.
class MarketCache {
  private checked = {history: new Map<string, Patch>(), details: new Map<string, Patch>()};
  readonly restored = new Set<Kind>();
  private listeners = new Set<() => void>();
  private snapshot: Snapshot | undefined;
  constructor(snapshot?: Snapshot) { this.snapshot = snapshot; }
  read = () => this.snapshot;
  subscribe = (notify: () => void) => {
    this.listeners.add(notify);
    return () => { this.listeners.delete(notify); };
  };

  has(job: Job, symbol: string) {
    const patch = this.checked[job.kind].get(symbol);
    return !!patch && complete(job, patch);
  }

  publish(pages: {kind: Kind; items: Page["items"]}[]) {
    if (!this.snapshot || !pages.length) return;
    const rows = this.snapshot.rows.map(row => {
      for (const {kind, items} of pages) {
        const patch = items[row.symbol];
        if (!patch) continue;
        this.checked[kind].set(row.symbol, patch);
        row = apply(row, patch);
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
  return !patch.missing?.length || !job.required.some(key =>
    (key === "growth" ? patch.eps_growth : patch.metrics[key]) == null && detailUnavailable(key, patch.missing));
}

async function fetchPage(data: Snapshot, kind: Kind, signal: AbortSignal, symbols?: string[]) {
  const params = new URLSearchParams({asset: data.asset!, as_of: data.as_of, kind});
  if (symbols) params.set("symbols", symbols.join(","));
  const route = symbols ? "market-page" : "market-cache";
  const page = await fetchJson<Page>("/api/screener/" + route + "?" + params, signal);
  signal.throwIfAborted();
  if (page.as_of !== data.as_of || page.asset !== data.asset || !page.items) {
    throw new Error("Market snapshot changed. Refresh to retry.");
  }
  return page.items;
}

// Read the local and shared indexes once per required dataset. A cache miss, disabled
// database or older server still works through the ordinary page route.
async function restore(pool: MarketCache, jobs: Job[], signal: AbortSignal) {
  const data = pool.read()!;
  const cold = jobs.filter(job => !pool.restored.has(job.kind));
  const pages = await Promise.all(cold.map(async ({kind}) => {
    try {
      return {kind, items: await fetchPage(data, kind, signal)};
    } catch {
      signal.throwIfAborted();
      return {kind, items: {}};
    }
  }));
  signal.throwIfAborted();
  for (const {kind} of pages) pool.restored.add(kind);
  pool.publish(pages);
}

// Fetch all required kinds for the same group before advancing to new
// symbols. Retry only omissions and failures relevant to active filters.
async function fetchGroup(pool: MarketCache, jobs: Job[], group: string[], signal: AbortSignal) {
  const pages = [];
  for (const job of jobs) {
    let remaining = group.filter(symbol => !pool.has(job, symbol));
    for (let attempt = 0; attempt < (job.visibleOnly ? 1 : 2) && remaining.length; attempt++) {
      const items = await fetchPage(pool.read()!, job.kind, signal, remaining);
      pages.push({kind: job.kind, items});
      remaining = remaining.filter(symbol => !items[symbol] || !complete(job, items[symbol]));
    }
  }
  signal.throwIfAborted();
  return pages;
}

function useVisiblePages(pool: MarketCache, jobs: Job[], visibleKey: string) {
  const [warning, setWarning] = useState("");
  useEffect(() => {
    setWarning("");
    if (!jobs.length || !visibleKey) return;
    const controller = new AbortController();
    const {signal} = controller;
    const task = async () => {
      const visible = visibleKey.split(",").filter(symbol => !jobs.every(job => pool.has(job, symbol)));
      for (let i = 0; i < visible.length; i += pageSize) {
        const pages = await fetchGroup(pool, jobs, visible.slice(i, i + pageSize), signal);
        signal.throwIfAborted();
        pool.publish(pages);
      }
    };
    const timer = window.setTimeout(() => {
      void task().catch(error => { if (!signal.aborted) setWarning(error.message); });
    }, 250);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [pool, jobs, visibleKey]);
  return warning;
}

type Demand = {jobs: Job[]; limit: number; remaining: number};
type Failure = {jobs: Job[]; message: string; symbols: Set<string>; stop: boolean};

export function useMarketScan(data: Snapshot | undefined, screen: ScreenState, columns: string[], rates: Price[] | undefined) {
  const pool = useMemo(() => cacheFor(data), [data]);
  const snapshot = useSyncExternalStore(pool.subscribe, pool.read);
  const columnKey = columns.join(",");
  const plan = useMemo(() => data?.directory ? scanPlan(data, screen, columnKey.split(","), []) : [],
    [data, screen, columnKey]);
  const full = useMemo(() => plan.filter(job => !job.visibleOnly), [plan]);
  const visible = useMemo(() => plan.filter(job => job.visibleOnly), [plan]);
  const [visibleKey, setVisibleKey] = useState("");
  const displayWarning = useVisiblePages(pool, visible, visibleKey);
  const [demand, setDemand] = useState<Demand>();
  const [failure, setFailure] = useState<Failure>();
  const failed = failure?.jobs === full ? failure : undefined;
  const {filters, period, rules, sort} = screen;
  const stocks = useMemo(() => snapshot ? measure(snapshot, period, rates ?? []) : [], [snapshot, period, rates]);
  const coverage = useMemo(() => {
    const ready = new Set<string>(), pending: string[] = [];
    for (const symbol of full[0]?.symbols ?? []) {
      if (full.every(job => pool.has(job, symbol))) ready.add(symbol);
      else if (!failed?.symbols.has(symbol)) pending.push(symbol);
    }
    return {ready, pending};
  }, [full, pool, snapshot, failed]);
  const {ready, pending} = coverage;
  const results = useMemo(() => {
    // Until the active sort or condition is available, a listing is unchecked.
    // Never count these rows as missing, or rank them alongside checked rows.
    const eligible = full.length && ready.size < full[0].symbols.length
      ? stocks.filter(row => ready.has(row.symbol)) : stocks;
    return screenResults(eligible, filters, sort, rules, full[0]?.filtersRows ? ready : undefined);
  }, [stocks, filters, sort, rules, full, ready]);

  // The table asks for another 50 matches at its scroll boundary. Cap each
  // request for sparse filters so an empty result cannot fetch the whole market.
  const request = demand?.jobs === full ? demand : undefined;
  const limit = request?.limit ?? batchSize;
  const remaining = request?.remaining ?? pageSize * 8;
  const more = pending.length > 0 && !failed?.stop;
  const hydrate = !!data?.directory?.indexed && more && full.some(job => !pool.restored.has(job.kind));
  const query = filters.search.trim().toLowerCase();
  const exact = more && query && pending[0] === full[0].symbols[0] &&
    data?.rows.some(row => row.symbol === pending[0] && exactTicker(row, query));
  const busy = more && (hydrate || (!!exact || results.rows.length < limit) && remaining > 0);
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
      const pages = await fetchGroup(pool, full, group, signal);
      signal.throwIfAborted();
      // Publish the batch and its retry state together. A subscription update
      // can advance this effect to the next batch before an awaited continuation.
      pool.publish(pages);
      const omitted = group.filter(symbol => !full.every(job => pool.has(job, symbol)));
      if (omitted.length) {
        const symbols = new Set([...(failed?.symbols ?? []), ...omitted]);
        setFailure({jobs: full, message: partialMessage, symbols, stop: omitted.length === group.length && symbols.size >= pageSize * 2});
      }
      setDemand({jobs: full, limit, remaining: remaining - group.length});
    };
    const timer = window.setTimeout(() => {
      void task().catch(error => {
        if (!signal.aborted) setFailure({jobs: full, message: error.message, symbols: new Set(), stop: true});
      });
    }, lastJobs.current === full || hydrate ? 0 : 180);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [pool, full, busy, hydrate, batch, failed, limit, remaining]);

  const loadMore = useCallback((target: number) => {
    setDemand({jobs: full, limit: target, remaining: target === Infinity ? Infinity : pageSize * 8});
  }, [full]);
  return {snapshot, stocks, ...results, pending: busy, more, loadMore, exhaustive: limit === Infinity,
    warning: failed?.message || displayWarning, partial: !!failed, setVisibleKey, needsVisible: !!visible.length};
}
