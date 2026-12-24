import { useEffect, useMemo, useState } from "react";
import { analysis } from "../../lib/analysis";
import { fetchJson } from "../../lib/api";
import {
  backtest, needsCashRates, portfolioSymbols, sharpeRatios, validateConfig,
  type Config, type EntryPlan, type Price, type Result,
} from "./simulate";
import { todayEastern } from "../../lib/format";
import { recentlyLoaded } from "../../lib/refresh";
import { yearsBefore } from "../../lib/returns";
import { readLocalJson, saveLocal, storageKeys } from "../../lib/storage";
import { yahooTicker } from "../../lib/ticker";
import { companyTicker } from "../../lib/tickerSearch";
import { useTabCache } from "../../lib/tabCache";
import { entryBudget, usesDipOrders } from "./entry";
import { archiveSymbols, funds, hosted } from "./publicFunds";

const simulation = analysis("backtest", backtest);

export type Allocation = { symbol: string; weight: string };
export type EntryDraft = {
  mode: EntryPlan["mode"];
  reservePct: string;
  months: string;
  autoAmounts?: boolean;
  tiers: {drop: string; amount: string}[];
};
export type Basket = { name: string; holdings: Allocation[]; entry?: EntryDraft };
export type Draft = Omit<Config, "initial" | "monthly" | "portfolios"> & {
  initial: string; monthly: string; portfolios: Basket[];
};
type Run = { draft: Draft; result: Result };
export type BacktestSession = { draft: Draft; run?: Run };

// Only resize the suggested purchases. Typed dollar amounts always stay fixed.
export function sizeOrders(entry: EntryDraft, initial: number): EntryDraft {
  if (!usesDipOrders(entry.mode) || (entry.tiers.length && !entry.autoAmounts)) return entry;
  const budget = Math.max(0, entryBudget(initial, Number(entry.reservePct)));
  const total = Math.round(budget * (entry.mode === "hybrid" ? 20 : 100));
  const first = Math.floor(total * .2), second = Math.floor(total * .3);
  const tiers = [first, second, total - first - second].map((value, i) => ({
    drop: entry.tiers[i]?.drop ?? String(5 + i * 10), amount: String(value / 100),
  }));
  return {...entry, autoAmounts: true, tiers};
}

const storageKey = hosted ? storageKeys.publicBacktest : storageKeys.localBacktest;

export function example(): Draft {
  const end = todayEastern();
  return {
    start: yearsBefore(end, 10), end, initial: "10000", monthly: "0", rebalance: "annually",
    portfolios: hosted ? [
      {name: "U.S. large cap", holdings: [{symbol: "TSP-C", weight: "100"}]},
      {name: "Balanced", holdings: [{symbol: "TSP-C", weight: "60"}, {symbol: "TSP-F", weight: "40"}]},
    ] : [
      {name: "Berkshire", holdings: [{symbol: "BRK.B", weight: "100"}]},
      {name: "Balanced", holdings: [{symbol: "VTI", weight: "60"}, {symbol: "BND", weight: "40"}]},
    ],
  };
}

export function equalWeights(holdings: Allocation[]) {
  const share = Math.floor(10000 / holdings.length);
  const extra = 10000 % holdings.length;
  return holdings.map((row, i) => ({ ...row, weight: String((share + (i < extra ? 1 : 0)) / 100) }));
}

export function entryFrom(entry: EntryDraft): EntryPlan {
  return {
    mode: entry.mode, reservePct: Number(entry.reservePct), months: Number(entry.months),
    tiers: entry.tiers.map(t => ({drop: Number(t.drop), amount: Number(t.amount)})),
  };
}

// Store the ticker selected by a full name so a directory refresh cannot
// change the meaning of a saved portfolio.
function resolveHoldingNames(draft: Draft): Draft {
  if (hosted) return draft;
  const portfolios = draft.portfolios.map(p => ({
    ...p, holdings: p.holdings.map(holding => {
      const ticker = companyTicker(holding.symbol);
      if (ticker === null) {
        throw new Error("Several tickers match " + holding.symbol + ". Select one from the suggestions.");
      }
      return ticker ? {...holding, symbol: ticker} : holding;
    }),
  }));
  return {...draft, portfolios};
}

function configFrom(draft: Draft): Config {
  const config = {
    start: draft.start, end: draft.end, rebalance: draft.rebalance,
    initial: Number(draft.initial), monthly: Number(draft.monthly),
    portfolios: draft.portfolios.map(p => ({
      name: p.name.trim(), holdings: p.holdings.map(h => ({symbol: yahooTicker(h.symbol), weight: Number(h.weight)})),
      entry: p.entry && entryFrom(p.entry),
    })),
  };
  validateConfig(config);
  if (config.end > todayEastern()) throw new Error("End date cannot be in the future.");
  if (hosted && portfolioSymbols(config).some(s => !funds.has(s) && !archiveSymbols.has(s))) {
    throw new Error("Choose a TSP fund or an asset from the historical archive.");
  }
  return config;
}

function restore(): Draft {
  try {
    const saved = readLocalJson(storageKey) as {draft?: Draft; latest?: boolean} | null;
    if (saved?.draft) {
      const {start, end, initial, monthly, rebalance, portfolios} = saved.draft;
      const draft: Draft = {start, end: saved.latest ? todayEastern() : end, initial, monthly, rebalance, portfolios};
      configFrom(draft);
      return draft;
    }
  } catch { /* Invalid or unavailable browser storage. */ }
  return example();
}

type History = {symbol: string; prices: Price[]};

async function loadRates(cache: ReturnType<typeof useTabCache>, signal: AbortSignal) {
  if (cache.treasury && recentlyLoaded(cache.treasury.received, 900_000)) return cache.treasury.rates;
  try {
    const {rates} = await fetchJson<{rates: Price[]}>("/api/backtest/rates/treasury", signal);
    if (!Array.isArray(rates) || !rates.length) throw new Error("Missing Treasury history");
    if (!signal.aborted) cache.treasury = {rates, received: Date.now()};
    return rates;
  } catch {
    return cache.treasury?.rates ?? [];
  }
}

// Fully invested portfolios can render before Sharpe is ready. Cash strategies
// use the exact same rate observations for their balances and Sharpe ratios.
export function useSharpe(result: Result) {
  const cache = useTabCache();
  const [rates, setRates] = useState(() => cache.treasury?.rates);
  useEffect(() => {
    if (result.sharpe) return;
    const controller = new AbortController();
    const { signal } = controller;
    void loadRates(cache, signal).then(next => {
      if (!signal.aborted) setRates(next);
    });
    return () => controller.abort();
  }, [cache, result]);
  return useMemo(() => result.sharpe ?? (rates && sharpeRatios(result, rates)), [result, rates]);
}

// Reuse recent symbols across weight changes without downloading the universe.
async function loadPrices(config: Config, signal: AbortSignal, cache: Map<string, {at: number; prices: Price[]}>) {
  const tickers = portfolioSymbols(config);
  const histories: Record<string, Price[]> = {};
  for (const symbol of cache.keys()) {
    if (!tickers.includes(symbol)) cache.delete(symbol);
  }
  async function worker() {
    while (!signal.aborted && tickers.length) {
      const symbol = tickers.shift()!;
      const saved = cache.get(symbol);
      if (saved && recentlyLoaded(saved.at)) {
        histories[symbol] = saved.prices;
        continue;
      }
      const historical = hosted && archiveSymbols.has(symbol);
      const url = historical ? "/data/history/" + symbol + ".json" : "/api/backtest/" + encodeURIComponent(symbol);
      const data = await fetchJson<History>(url, signal);
      if (signal.aborted) return;
      if (data.symbol !== symbol || !Array.isArray(data.prices)) throw new Error("Invalid history for " + symbol + ".");
      histories[symbol] = data.prices;
      cache.set(symbol, {at: Date.now(), prices: data.prices});
    }
  }
  await Promise.all(Array.from({length: Math.min(4, tickers.length)}, worker));
  return histories;
}

export function useBacktest() {
  const cache = useTabCache();
  const [draft, setDraft] = useState(() => cache.backtest?.draft ?? restore());
  const [run, setRun] = useState(cache.backtest?.run);
  const [request, setRequest] = useState<{draft: Draft} | null>(() => run ? null : {draft});
  const [error, setError] = useState("");
  const [prices] = useState(() => new Map<string, {at: number; prices: Price[]}>());
  useEffect(() => { cache.backtest = {draft, run}; }, [draft, run, cache]);

  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    const {signal} = controller;
    async function execute(submitted: Draft) {
      try {
        const next = resolveHoldingNames(submitted);
        const config = configFrom(next);
        setDraft(current => current === submitted ? next : current);
        const [histories, rates] = await Promise.all([
          loadPrices(config, signal, prices),
          needsCashRates(config) ? loadRates(cache, signal) : undefined,
        ]);
        if (signal.aborted) return;
        const result = await simulation.run([config, histories, rates], signal);
        if (signal.aborted) return;
        setRun({draft: next, result});
        saveLocal(storageKey, {draft: next, latest: next.end === todayEastern()});
      } catch (cause) {
        if (signal.aborted) return;
        setError(cause instanceof Error ? cause.message : "Could not run this backtest.");
      } finally {
        if (!signal.aborted) setRequest(null);
      }
    }
    // A strict-mode remount can discard a run before its first request.
    queueMicrotask(() => { if (!signal.aborted) void execute(request.draft); });
    return () => controller.abort();
  }, [request, prices, cache]);

  function change(next: Draft) {
    setError("");
    if (next.initial === draft.initial) setDraft(next);
    else setDraft({...next, portfolios:next.portfolios.map(p =>
      p.entry?.autoAmounts ? {...p, entry:sizeOrders(p.entry, Number(next.initial))} : p)});
  }
  function submit(next: Draft) {
    change(next);
    setRequest({draft: next});
  }
  const dirty = !!run && JSON.stringify(run.draft) !== JSON.stringify(draft);
  return {draft, run, change, submit, dirty, error, busy: !!request};
}
