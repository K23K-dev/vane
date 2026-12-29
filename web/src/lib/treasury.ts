import type { Price } from "../features/backtest/simulate";
import { fetchJson } from "./api";
import { recentlyLoaded } from "./refresh";
import type { useTabCache } from "./tabCache";

export async function loadRates(cache: ReturnType<typeof useTabCache>, signal: AbortSignal) {
  if (cache.treasury && recentlyLoaded(cache.treasury.received, 900_000)) return cache.treasury.rates;
  try {
    const {rates} = await fetchJson<{rates: Price[]}>("/api/backtest/rates/treasury", signal);
    if (!Array.isArray(rates) || !rates.length) throw new Error("Missing Treasury history");
    if (!signal.aborted) cache.treasury = {rates, received: Date.now()};
    return rates;
  } catch {
    return cache.treasury?.rates ?? [];
  }
}
