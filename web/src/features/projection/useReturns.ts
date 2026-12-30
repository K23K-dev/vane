import { useEffect, useMemo, useState } from "react";
import { hasSessionGap } from "../../charts/equitySessions";
import { fetchJson } from "../../lib/api";
import { validDate } from "../../lib/format";
import { recentlyLoaded } from "../../lib/refresh";
import { cagrPct, yearsBefore } from "../../lib/returns";
import { useTabCache } from "../../lib/tabCache";
import { isPriceTicker } from "../../lib/ticker";
import { archiveSymbols, funds, hosted } from "../backtest/publicFunds";
import type { Price } from "../backtest/simulate";

export type ReturnHistory = {
  cagr: number | null;
  start?: string;
  end?: string;
  partial?: boolean;
  loading?: boolean;
  error?: string;
  archive?: boolean;
};

type History = { symbol: string; prices: Price[] };
type PriceCache = ReturnType<typeof useTabCache>["prices"];
const archived = (symbol: string) => hosted && archiveSymbols.has(symbol);

async function load(symbol: string, cache: PriceCache, signal: AbortSignal) {
  if (!isPriceTicker(symbol)) throw new Error("Check the ticker.");
  if (hosted && !funds.has(symbol) && !archived(symbol)) {
    throw new Error("Price history is available for TSP funds and archived tickers only.");
  }
  const saved = cache.get(symbol);
  const recent = saved && (archived(symbol) || recentlyLoaded(saved.at));
  const path = archived(symbol) ? "/data/history/" + symbol + ".json" : "/api/backtest/" + encodeURIComponent(symbol);
  const data = recent ? {symbol, prices: saved.prices} : await fetchJson<History>(path, signal);
  signal.throwIfAborted();
  if (data?.symbol !== symbol || !Array.isArray(data.prices) || !data.prices.length ||
      data.prices.some((p, i) => !validDate(p?.date) || !Number.isFinite(p.value) || p.value <= 0 ||
        (i > 0 && p.date <= data.prices[i - 1].date))) {
    throw new Error("Invalid price history.");
  }
  if (!recent) {
    cache.set(symbol, {at: Date.now(), prices: data.prices});
    if (cache.size > 40) cache.delete(cache.keys().next().value!);
  }
  return data.prices;
}

function historicalReturn(prices: Price[], period: number): ReturnHistory {
  // Use the final published session even when the feed is a fixed archive.
  const last = prices[prices.length - 1];
  const cutoff = yearsBefore(last.date, period);
  let i = prices.length - 1;
  while (i > 0 && prices[i].date > cutoff) i--;
  const first = prices[i], start = first.date, end = last.date;
  // Weekends and holidays may move the start back a few days. A large
  // hole around the cutoff must not silently extend the selected period.
  if (hasSessionGap(Date.parse(start), Date.parse(cutoff))) {
    return {cagr: null, error: "No closing price near the start of the selected period."};
  }
  const cagr = cagrPct(last.value / first.value, Date.parse(start), Date.parse(end));
  const range = {start, end, partial: start > cutoff};
  if (cagr === null) return {...range, cagr, error: "Less than a year of history."};
  if (!Number.isFinite(cagr)) return {...range, cagr: null, error: "Invalid price history."};
  return {...range, cagr};
}

export function useReturns(symbols: string[], period: number, revision = 0): Record<string, ReturnHistory> {
  const {prices} = useTabCache();
  const key = JSON.stringify([...new Set(symbols.filter(s => s.trim()))].sort());
  const tickers = useMemo(() => JSON.parse(key) as string[], [key]);
  const [pending] = useState(() => new Map<string, AbortController>());
  const [loaded, setLoaded] = useState(() => new Map<string, Price[] | string>());

  useEffect(() => () => {
    for (const request of pending.values()) request.abort();
    pending.clear();
  }, [pending]);

  // Reset retries failures without discarding successful histories or pending requests.
  useEffect(() => {
    setLoaded(current => {
      const valid = new Map([...current].filter(([, data]) => typeof data !== "string"));
      return valid.size === current.size ? current : valid;
    });
  }, [revision]);

  useEffect(() => {
    // Keep requests for unaffected holdings running when one row changes.
    for (const [symbol, request] of pending) {
      if (tickers.includes(symbol)) continue;
      request.abort();
      pending.delete(symbol);
    }
    if ([...loaded.keys()].some(symbol => !tickers.includes(symbol))) {
      setLoaded(current => new Map([...current].filter(([symbol]) => tickers.includes(symbol))));
    }
    for (const symbol of tickers) {
      if (pending.size >= 4) break;
      if (loaded.has(symbol) || pending.has(symbol)) continue;
      const controller = new AbortController();
      const {signal} = controller;
      pending.set(symbol, controller);
      queueMicrotask(async () => {
        if (signal.aborted) return;
        let result: Price[] | string;
        try {
          result = await load(symbol, prices, signal);
        } catch (cause) {
          result = cause instanceof Error && !(cause instanceof SyntaxError || cause instanceof TypeError)
            && cause.message ? cause.message : "Could not load price history.";
        }
        if (signal.aborted) return;
        pending.delete(symbol);
        setLoaded(current => new Map(current).set(symbol, result));
      });
    }
  }, [tickers, loaded, pending, prices]);

  return useMemo(() => Object.fromEntries(tickers.map(symbol => {
    const data = loaded.get(symbol);
    const history = data === undefined ? {cagr: null, loading: true}
      : typeof data === "string" ? {cagr: null, error: data}
      : historicalReturn(data, period);
    return [symbol, {...history, archive: archived(symbol)}];
  })), [tickers, loaded, period]);
}
