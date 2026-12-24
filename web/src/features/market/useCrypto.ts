import { useEffect } from "react";
import { fetchJson } from "../../lib/api";
import { isoDay } from "../../lib/format";
import { validSeries } from "../../lib/historyStore";
import { pollVisible, recentlyLoaded, useFeed } from "../../lib/refresh";
import { useTabCache, type CryptoPreview } from "../../lib/tabCache";

type CryptoId = "btc" | "crypto_fear_greed";

// A slow or missing feed should not hold up the other chart.
export function useCrypto(id: CryptoId, active: boolean, revision = 0) {
  const { crypto } = useTabCache();
  const { data: preview, loading, failed, update } = useFeed(crypto.get(id)?.data);
  useEffect(() => active ? pollVisible(async signal => {
    const entry = crypto.get(id);
    if (entry?.revision === revision && recentlyLoaded(entry.received)
      && entry.data.series.as_of === isoDay()) return;
    return update(signal, async publish => {
      const data = await fetchJson<CryptoPreview>("/api/crypto/" + id, signal);
      if (!validSeries(data?.series, id)) throw new Error("Invalid crypto data");
      publish(data);
      crypto.set(id, { data, received: Date.now(), revision });
    });
  }) : undefined, [active, crypto, id, revision, update]);
  return { preview, loading, failed };
}
