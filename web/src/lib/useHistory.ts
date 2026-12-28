import { useEffect, useMemo, useState } from "react";
import { fetchJson } from "./api";
import {
  historyKey, readHistory, rememberHistory, reusableHistory, validSeries, type HistoryCheck, type HistoryEntry,
} from "./historyStore";
import type { Indicator } from "./market";
import { useTabCache } from "./tabCache";

// Crypto has no snapshot header. Its spot price can change throughout the same UTC day.
export const cryptoSnapshot = (series: Indicator) => [series.as_of, series.source].join("/");

type HistoryRequest = {
  expectedDate?: string | null;
  expectedValue?: number | null;
  years?: number;
  accept?: HistoryCheck;
};

async function loadHistory(id: string, snapshot: string, signal: AbortSignal,
  {expectedDate, expectedValue, years, accept}: HistoryRequest) {
  const saved = await readHistory(id, snapshot, years, accept);
  if (saved) return { snapshot, series: saved, years };

  const crypto = id === "btc" || id === "crypto_fear_greed";
  const path = crypto
    ? "/api/crypto/" + id + "/history" : "/api/market/history/" + historyKey(encodeURIComponent(id), years);
  let version: string | null = null;
  const series = await fetchJson<Indicator>(path, signal, response => {
    version = response.headers?.get?.("X-Market-Snapshot") ?? null;
  });
  signal.throwIfAborted();
  if (!validSeries(series, id) || (accept && !accept(series))) throw new Error("Invalid indicator history");
  if (crypto && (cryptoSnapshot(series) !== snapshot || series.history.at(-1)?.date !== series.as_of)) {
    throw new Error("Crypto history and preview do not match");
  }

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
  years?: number, check?: HistoryCheck) {
  const { histories } = useTabCache();
  const [loaded, setEntry] = useState<HistoryEntry>();
  const expectedDate = preview?.as_of, expectedValue = preview?.value;
  // The hosted API can supplement an older publication with a new put/call
  // report. Check the close as well as the snapshot in memory, on disk and on fetch.
  const accept = useMemo(() => {
    if (id !== "put_call" || !expectedDate || expectedValue == null) return check;
    return (series: Indicator) => {
      const last = series.history.at(-1);
      return series.as_of === expectedDate && series.value === expectedValue &&
        last?.date === expectedDate && last.value === expectedValue && (!check || check(series));
    };
  }, [id, expectedDate, expectedValue, check]);
  // A preset can enable an indicator that was off when this tab reopened.
  const full = id ? histories.get(id) : undefined;
  const cached = id ? histories.get(historyKey(id, years)) : undefined;
  const entry = useMemo(() => {
    if (!id || !snapshot) return;
    // Cycles can display fresh closes while candles are unavailable, but should
    // recheck on the next visit. CTA and Signals can reuse the closes as-is.
    const reusable = (series: Indicator) => (!years || reusableHistory(series)) && (!accept || accept(series));
    if (full?.snapshot === snapshot && reusable(full.series)) return full;
    if (loaded?.series.id === id && loaded.snapshot === snapshot && loaded.years === years
      && (!accept || accept(loaded.series))) return loaded;
    if (cached && reusable(cached.series)) return cached;
  }, [id, snapshot, years, full, loaded, cached, accept]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
    if (!id || !snapshot || entry?.snapshot === snapshot) return;
    const controller = new AbortController();
    const { signal } = controller;
    const request = {expectedDate, expectedValue, years, accept};
    void loadHistory(id, snapshot, signal, request).then(next => {
      if (signal.aborted) return;
      histories.set(historyKey(id, years), next);
      setEntry(next);
    }).catch(() => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [entry, histories, id, snapshot, revision, expectedDate, expectedValue, years, accept]);
  return { entry, failed };
}
