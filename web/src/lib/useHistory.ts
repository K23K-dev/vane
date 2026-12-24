import { useEffect, useState } from "react";
import { fetchJson } from "./api";
import { historyKey, readHistory, rememberHistory, validSeries, type HistoryEntry } from "./historyStore";
import type { Indicator } from "./market";
import { useTabCache } from "./tabCache";

async function loadHistory(id: string, snapshot: string, signal: AbortSignal,
  expectedDate?: string | null, expectedValue?: number | null, years?: number) {
  const saved = await readHistory(id, snapshot, years);
  if (saved) return { snapshot, series: saved, years };

  const path = id === "btc" || id === "crypto_fear_greed"
    ? "/api/crypto/" + id + "/history" : "/api/market/history/" + historyKey(encodeURIComponent(id), years);
  let version: string | null = null;
  const series = await fetchJson<Indicator>(path, signal, response => {
    version = response.headers?.get?.("X-Market-Snapshot") ?? null;
  });
  signal.throwIfAborted();
  if (!validSeries(series, id)) throw new Error("Missing indicator history");

  // Workers can timestamp the same close differently. Display it, but only
  // persist exact snapshot matches for the next visit.
  const entry = { snapshot, series, years };
  if (!version || version === snapshot) {
    void rememberHistory(entry);
  } else if (!expectedDate || series.as_of !== expectedDate || series.value !== expectedValue) {
    throw new Error("History and summary refer to different closes");
  }
  return entry;
}

// A preview has enough closes for sparklines, but never use it for chart percentiles.
export function useHistory(id: string | undefined, snapshot: string | undefined, revision?: number, preview?: Indicator,
  years?: number) {
  const { histories } = useTabCache();
  const [loaded, setEntry] = useState<HistoryEntry>();
  // A preset can enable an indicator that was off when this tab reopened.
  const full = id ? histories.get(id) : undefined;
  const entry = !id || !snapshot ? undefined
    : full?.snapshot === snapshot ? full
    : loaded?.series.id === id && loaded.snapshot === snapshot && loaded.years === years ? loaded
    : histories.get(historyKey(id, years));
  const [failed, setFailed] = useState(false);
  const expectedDate = preview?.as_of, expectedValue = preview?.value;
  useEffect(() => {
    setFailed(false);
    if (!id || !snapshot || entry?.snapshot === snapshot) return;
    const controller = new AbortController();
    const { signal } = controller;
    void loadHistory(id, snapshot, signal, expectedDate, expectedValue, years).then(next => {
      if (signal.aborted) return;
      histories.set(historyKey(id, years), next);
      setEntry(next);
    }).catch(() => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [entry, histories, id, snapshot, revision, expectedDate, expectedValue, years]);
  return { entry, failed };
}
