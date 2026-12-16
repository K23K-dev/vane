import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { pollVisible } from "../../lib/refresh";
import { recentlyLoaded, useTabCache, type CryptoPreview } from "../../lib/tabCache";

type CryptoId = "btc" | "crypto_fear_greed";

// A slow or missing feed should not hold up the other chart.
export function useCrypto(id: CryptoId, active: boolean, revision = 0) {
  const { crypto } = useTabCache();
  const [preview, setPreview] = useState(() => crypto.get(id)?.data);
  const [loading, setLoading] = useState(!preview);
  useEffect(() => active ? pollVisible(async signal => {
    const entry = crypto.get(id);
    if (entry?.revision === revision && recentlyLoaded(entry.received)
      && entry.data.series.as_of === new Date().toISOString().slice(0, 10)) return;
    setLoading(true);
    try {
      const data = await fetchJson<CryptoPreview>("/api/crypto/" + id, signal);
      if (signal.aborted) return;
      if (data?.series?.id !== id || !Array.isArray(data.series.history)) throw new Error("Invalid crypto data");
      crypto.set(id, { data, received: Date.now(), revision });
      setPreview(data);
    } catch {
      if (signal.aborted) return;
      crypto.delete(id);
      setPreview(undefined);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }) : undefined, [active, crypto, id, revision]);
  return { preview, loading };
}
