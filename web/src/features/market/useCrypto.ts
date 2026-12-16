import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { validSeries } from "../../lib/historyStore";
import { pollVisible, recentlyLoaded } from "../../lib/refresh";
import { useTabCache, type CryptoPreview } from "../../lib/tabCache";

type CryptoId = "btc" | "crypto_fear_greed";

// A slow or missing feed should not hold up the other chart.
export function useCrypto(id: CryptoId, active: boolean, revision = 0) {
  const { crypto } = useTabCache();
  const [preview, setPreview] = useState(() => crypto.get(id)?.data);
  const [loading, setLoading] = useState(!preview);
  const [failed, setFailed] = useState(false);
  useEffect(() => active ? pollVisible(async signal => {
    const entry = crypto.get(id);
    if (entry?.revision === revision && recentlyLoaded(entry.received)
      && entry.data.series.as_of === new Date().toISOString().slice(0, 10)) return;
    setLoading(true);
    try {
      const data = await fetchJson<CryptoPreview>("/api/crypto/" + id, signal);
      if (signal.aborted) return;
      if (!validSeries(data?.series, id)) throw new Error("Invalid crypto data");
      crypto.set(id, { data, received: Date.now(), revision });
      setPreview(data);
      setFailed(false);
    } catch {
      if (signal.aborted) return;
      setFailed(true);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }) : undefined, [active, crypto, id, revision]);
  return { preview, loading, failed };
}
