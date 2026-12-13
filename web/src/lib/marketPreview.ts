import type { Indicator, MarketSnapshot } from "./market";

// Only public data for the opening view survives a new browser session.
export const openingIndicator = "spy";
const overviewKey = "disclosed.market-summary.v1";
const historyKey = `vane.market-${openingIndicator}.v1`;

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

export function savedOpeningHistory(snapshot: string): Indicator | undefined {
  if (!recent(snapshot)) return;
  try {
    const saved = JSON.parse(localStorage.getItem(historyKey) ?? "null");
    if (saved?.snapshot === snapshot && saved.series?.id === openingIndicator
      && Array.isArray(saved.series.history) && saved.series.history.length) return saved.series;
  } catch { /* Fetch the chart normally. */ }
}

export function rememberOpeningHistory(snapshot: string, series: Indicator) {
  try { localStorage.setItem(historyKey, JSON.stringify({ snapshot, series })); } catch { /* Storage is optional. */ }
}
