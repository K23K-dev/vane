import { useEffect, useState } from "react";
import { fetchJson } from "./api";
import type { Indicator } from "./market";
import { openingIndicator, rememberOpeningHistory, savedOpeningHistory } from "./marketPreview";
import { useTabCache } from "./tabCache";

// A preview has enough closes for sparklines, but never use it for chart percentiles.
export function useHistory(id: string | undefined, snapshot: string, revision?: number) {
  const { histories } = useTabCache();
  const [loaded, setEntry] = useState(() => {
    if (id !== openingIndicator || histories.has(id)) return;
    const series = savedOpeningHistory(snapshot);
    return series && { snapshot, series };
  });
  // A preset can enable an indicator that was off when this tab reopened.
  const entry = !id ? undefined : loaded?.series.id === id ? loaded : histories.get(id);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!id || entry?.snapshot === snapshot) return;
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    async function load(id: string) {
      try {
        const path = id === "btc" || id === "crypto_fear_greed"
          ? "/api/crypto/" + id + "/history" : "/api/market/history/" + encodeURIComponent(id);
        const series = await fetchJson<Indicator>(path, signal);
        if (signal.aborted) return;
        if (series.id !== id || !Array.isArray(series.history) || !series.history.length) {
          throw new Error("Missing indicator history");
        }
        const next = { snapshot, series };
        histories.set(id, next);
        if (id === openingIndicator) rememberOpeningHistory(snapshot, series);
        setEntry(next);
      } catch {
        if (!signal.aborted) setFailed(true);
      }
    }
    void load(id);
    return () => controller.abort();
  }, [entry, histories, id, snapshot, revision]);
  return { entry, failed };
}
