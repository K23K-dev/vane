import { useEffect, useRef, useState } from "react";
import { fetchJson } from "../../lib/api";
import { validDate } from "../../lib/format";
import { recentSnapshot } from "../../lib/historyStore";
import type { MarketSnapshot } from "../../lib/market";
import { pollVisible, recentlyLoaded } from "../../lib/refresh";
import { readLocalJson, saveLocal } from "../../lib/storage";

const overviewKey = "disclosed.market-summary.v1";

function isMarketSnapshot(value: unknown): value is MarketSnapshot {
  const data = value as Partial<MarketSnapshot> | null;
  return typeof data?.as_of === "string" && Number.isFinite(Date.parse(data.as_of))
    && (data.expected_session === undefined || validDate(data.expected_session))
    && (data.stale_monthly === undefined || Array.isArray(data.stale_monthly))
    && Array.isArray(data.indicators) && data.indicators.every(item =>
      typeof item?.id === "string" && Array.isArray(item.history))
    && Array.isArray(data.sectors) && data.sectors.every(item => typeof item?.ticker === "string")
    && Array.isArray(data.warnings)
    && (data.partial_history === undefined || Array.isArray(data.partial_history));
}

function savedMarket() {
  const data = readLocalJson(overviewKey);
  return isMarketSnapshot(data) && recentSnapshot(data.as_of) && data.partial_history ? data : null;
}

// The dashboard owns one summary across Market, Signals and Options. Only live
// readings can supply volatility values to Options.
export function useMarket(active: boolean) {
  const [preview] = useState(savedMarket);
  const [live, setLive] = useState<MarketSnapshot | null>(null);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const last = useRef<{ received: number; revision: number; refreshAt: number } | null>(null);

  useEffect(() => {
    if (!active) return;
    function due() {
      const previous = last.current;
      return previous?.revision !== revision || (!recentlyLoaded(previous.received) && Date.now() >= previous.refreshAt);
    }
    return pollVisible(async signal => {
      setLoading(true);
      setError("");
      try {
        const next = await fetchJson<unknown>("/api/market/summary", signal);
        if (signal.aborted) return;
        if (!isMarketSnapshot(next)) throw new Error("Invalid market summary.");
        const empty = !next.indicators.length && !next.sectors.length;
        if (empty && (last.current || preview)) throw new Error("No market data returned.");
        last.current = { received: Date.now(), revision, refreshAt: Date.parse(next.refresh_at ?? "") || 0 };
        // Session and monthly release deadlines can advance without a new snapshot.
        setLive(next);
        if (!empty) saveLocal(overviewKey, next.partial_history ? next : null);
      } catch (reason) {
        if (!signal.aborted) setError(reason instanceof Error ? reason.message : "Market data unavailable.");
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }, due);
  }, [active, revision, preview]);

  const data = live ?? preview;
  return {
    data, loading: loading || (active && !data && !error), saved: !live && !!preview, revision,
    error: data && error ? "Showing earlier data. " + error : error,
    onRefresh: () => setRevision(value => value + 1),
  };
}
