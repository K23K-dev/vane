import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { recentlyLoaded, useTabCache } from "../../lib/tabCache";
import type { Scan } from "./screener";

export function useScan() {
  const cache = useTabCache();
  const [data, setData] = useState(cache.screener?.data);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(!data);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!revision && cache.screener && !cache.screener.data.refreshing && recentlyLoaded(cache.screener.received)) return;
    const controller = new AbortController();
    const {signal} = controller;
    let timer: number;
    async function read(force = false) {
      setError("");
      try {
        const data = await fetchJson<Scan>("/api/screener" + (force ? "?refresh=true" : ""), signal);
        if (signal.aborted) return;
        if (data.stocks.length) cache.screener = {data, received: Date.now()};
        setData(data);
        setBusy(data.refreshing);
        if (data.refreshing) timer = window.setTimeout(read, 4000);
      } catch (err) {
        if (!signal.aborted) {
          setError(err instanceof Error ? err.message : "Stock data unavailable.");
          setBusy(false);
        }
      }
    }
    setBusy(true);
    void read(revision > 0);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [cache, revision]);
  return {data, busy, error, refresh: () => setRevision(r => r + 1)};
}
