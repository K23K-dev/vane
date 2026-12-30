import { useEffect, useMemo, useState } from "react";
import { todayEastern } from "../../lib/format";
import { pollVisible, recentlyLoaded } from "../../lib/refresh";
import { useTabCache } from "../../lib/tabCache";
import { loadChain, selectStrike, type OptionChain, type OptionSide } from "./options";

function savedChain(chain?: OptionChain | null): OptionChain | null {
  return chain ? { ...chain, quote_cached: true } : null;
}

// Give a fast live response a head start. A saved quote is useful only while
// the same request is pending, so cancel the timer or fetch when it finishes.
function schedulePreview(ticker: string, side: OptionSide, expiry: string, signal: AbortSignal,
  publish: (chain: OptionChain) => void) {
  const controller = new AbortController();
  const timer = window.setTimeout(async () => {
    try {
      const cached = await loadChain(side, ticker, expiry, controller.signal, "saved");
      if (!controller.signal.aborted && cached.quote_cached && cached.rows.length) publish(cached);
    } catch { /* A matching recent chain may not exist. */ }
  }, 90);
  function cancel() {
    window.clearTimeout(timer);
    controller.abort();
    signal.removeEventListener("abort", cancel);
  }
  signal.addEventListener("abort", cancel);
  return cancel;
}

// The workspace is keyed by ticker and side. A saved selection seeds the first
// request only. Pinning or unpinning a contract does not reload its quotes.
export function useOptionChain(ticker: string, side: OptionSide, initial: {expiry: string; symbol: string} | null) {
  const cache = useTabCache();
  const today = todayEastern();
  const [expiry, setExpiry] = useState(() => initial && initial.expiry >= today ? initial.expiry : "");
  const [symbol, setSymbol] = useState<string | null>(() => expiry && initial ? initial.symbol : null);
  const [data, setData] = useState(() => savedChain(cache.chain(ticker, side, expiry)?.data));
  const [loading, setLoading] = useState(!data);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const displayedExpiry = expiry || data?.expiry || "";
  const chain = data?.expiry && data.expiry >= today ? data : null;
  const contract = useMemo(() => chain ? selectStrike(chain.rows, chain.spot, symbol, side) : undefined,
    [chain, symbol, side]);

  function refresh() {
    setExpiry(displayedExpiry);
    setVersion(value => value + 1);
  }

  function selectExpiry(next: string, nextSymbol: string | null = null) {
    setSymbol(nextSymbol);
    setVersion(0);
    if (next === expiry) return;
    setExpiry(next);
    const hit = cache.chain(ticker, side, next);
    setData(savedChain(hit?.data));
    setLoading(!hit);
  }

  useEffect(() => {
    let last: OptionChain | undefined = cache.chain(ticker, side, expiry)?.data;
    setError("");
    return pollVisible(async (signal, background) => {
      if (background && last?.refresh_after && Date.parse(last.refresh_after) > Date.now()) return;
      const today = todayEastern();
      const requested = expiry || (background && last?.expiry && last.expiry >= today ? last.expiry : "");
      const manual = !background && version > 0;
      const hit = cache.chain(ticker, side, requested);
      if (!manual && hit && recentlyLoaded(hit.received)) {
        setLoading(false);
        return;
      }
      setLoading(true);
      // Keep delayed quotes visible during revalidation, except on expiration
      // day when only the server knows whether trading has already closed.
      const visible = hit?.data ?? (background && last?.expiry && last.expiry > today ? last : null);
      setData(savedChain(visible));
      let preview: OptionChain | undefined;
      const cancelPreview = visible ? undefined : schedulePreview(ticker, side, requested, signal, cached => {
        preview = cached;
        setData(cached);
      });
      try {
        const result = await loadChain(side, ticker, requested, signal, manual ? "refresh" : "normal");
        if (signal.aborted) return;
        // Keep a matching prior chain on temporary failure, never a retired expiry.
        const prior = hit?.data ?? preview;
        if (!result.rows.length && prior?.expiry && (!result.expiry || result.expiry === prior.expiry)
          && (!result.expirations.length || result.expirations.includes(prior.expiry))) {
          throw new Error("No updated quotes.");
        }
        cache.remember(result, requested);
        // A default expiration can roll over while the tab is open. A missing
        // strike within the same expiration must remain selected for a retry.
        const previousExpiry = last?.expiry ?? preview?.expiry;
        // A poll for the old default may return no chain and a list of
        // remaining expirations. Clear its strike before the next default poll.
        const rolled = !expiry && previousExpiry && (result.expiry
          ? previousExpiry !== result.expiry
          : result.expirations.length > 0 && !result.expirations.includes(previousExpiry));
        last = result;
        setData(result);
        setSymbol(previous => {
          if (previous && !rolled) return previous;
          return selectStrike(result.rows, result.spot, null, side)?.symbol ?? null;
        });
        setError("");
      } catch {
        if (signal.aborted) return;
        const fallback = cache.chain(ticker, side, requested)?.data ?? preview;
        setData(savedChain(fallback));
        setError(fallback ? "Refresh failed" : "The option chain is unavailable.");
      } finally {
        cancelPreview?.();
        if (!signal.aborted) setLoading(false);
      }
    });
  }, [cache, side, ticker, expiry, version]);

  return {
    today, data, chain, contract, symbol, expiry, displayedExpiry, loading, error,
    refresh, selectExpiry, selectContract: setSymbol,
  };
}
