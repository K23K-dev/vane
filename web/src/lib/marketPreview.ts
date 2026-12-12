import type { Indicator, MarketSnapshot } from "./market";

// Only public data for the opening view survives a new browser session.
const overviewKey = "disclosed.market-summary.v1";
const capeKey = "disclosed.market-cape.v1";

function recent(stamp: string) {
  const age = Date.now() - Date.parse(stamp);
  return age >= 0 && age < 24 * 60 * 60_000;
}

export function savedMarket(): MarketSnapshot | null {
  try {
    const data: MarketSnapshot | null = JSON.parse(localStorage.getItem(overviewKey) ?? "null");
    if (data && recent(data.as_of) && Array.isArray(data.partial_history)
      && Array.isArray(data.sectors) && Array.isArray(data.indicators)
      && data.indicators.every(item => Array.isArray(item?.history))) return data;
  } catch { /* Ignore inaccessible or damaged browser storage. */ }
  return null;
}

export function rememberMarket(data: MarketSnapshot) {
  if (!data.indicators.length && !data.sectors.length) return;
  try { localStorage.setItem(overviewKey, JSON.stringify(data)); } catch { /* Storage is optional. */ }
}

export function savedCape(snapshot: string): Indicator | undefined {
  if (!recent(snapshot)) return;
  try {
    const saved = JSON.parse(localStorage.getItem(capeKey) ?? "null");
    if (saved?.snapshot === snapshot && saved.series?.id === "cape"
      && Array.isArray(saved.series.history) && saved.series.history.length) return saved.series;
  } catch { /* Fetch the chart normally. */ }
}

export function rememberCape(snapshot: string, series: Indicator) {
  try { localStorage.setItem(capeKey, JSON.stringify({ snapshot, series })); } catch { /* Storage is optional. */ }
}
