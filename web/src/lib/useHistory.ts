import { useEffect, useMemo, useState } from "react";
import { fetchJson } from "./api";
import { openingIndicator, readHistory, rememberHistory, reusableHistory, savedOpeningHistory, validSeries, type HistoryEntry } from "./historyStore";
import type { Indicator } from "./market";
import { useTabCache } from "./tabCache";

async function loadHistory(id: string, snapshot: string, signal: AbortSignal,
  expectedDate?: string | null, expectedValue?: number | null) {
  const saved = await readHistory(id, snapshot);
  if (saved) return { snapshot, series: saved };

  const path = id === "btc" || id === "crypto_fear_greed"
    ? "/api/crypto/" + id + "/history" : "/api/market/history/" + encodeURIComponent(id);
  let version: string | null = null;
  const series = await fetchJson<Indicator>(path, signal, response => {
    version = response.headers?.get?.("X-Market-Snapshot") ?? null;
  });
  signal.throwIfAborted();
  if (!validSeries(series, id)) throw new Error("Missing indicator history");

  // Workers can timestamp the same close differently. Display it, but only
  // persist exact snapshot matches for the next visit.
  const entry = { snapshot, series };
  if (!version || version === snapshot) {
    if (reusableHistory(series)) void rememberHistory(entry);
  } else if (!expectedDate || series.as_of !== expectedDate || series.value !== expectedValue) {
    throw new Error("History and summary refer to different closes");
  }
  return entry;
}

// A preview has enough closes for sparklines, but never use it for chart percentiles.
export function useHistory(id: string | undefined, snapshot: string | undefined, revision?: number, preview?: Indicator) {
  const { histories } = useTabCache();
  const [loaded, setEntry] = useState<HistoryEntry>();
  // The 1D chart can mount before we know which saved history is eligible.
  const saved = useMemo(() => {
    if (snapshot && id === openingIndicator && !histories.has(id)) return savedOpeningHistory(snapshot);
  }, [id, snapshot, histories]);
  // A preset can enable an indicator that was off when this tab reopened.
  const entry = !id || !snapshot ? undefined : histories.get(id) ?? (loaded?.series.id === id ? loaded : saved);
  const [failed, setFailed] = useState(false);
  const expectedDate = preview?.as_of, expectedValue = preview?.value;
  useEffect(() => {
    setFailed(false);
    if (!id || !snapshot) return;
    if (entry?.snapshot === snapshot) {
      histories.set(id, entry);
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    void loadHistory(id, snapshot, signal, expectedDate, expectedValue).then(next => {
      if (signal.aborted) return;
      histories.set(id, next);
      setEntry(next);
    }).catch(() => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [entry, histories, id, snapshot, revision, expectedDate, expectedValue]);
  return { entry, failed };
}
