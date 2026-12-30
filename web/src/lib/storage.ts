import type { OptionSide } from "../features/options/options";

// Older preferences still use "disclosed". Keep these names stable across releases.
export const storageKeys = {
  theme: "vane.theme",
  compactNav: "disclosed.compact-nav",
  chartType: "disclosed.market-chart.v1",
  marketSummary: "disclosed.market-summary.v1",
  optionTicker: "disclosed.put-ticker.v1",
  optionPin: (ticker: string, side: OptionSide) => "disclosed." + ticker.toLowerCase() + ".pinned-" + side + ".v1",
  bitcoinOverlays: "vane.bitcoin-overlays.v1",
  equityOverlays: "vane.equity-overlays.v1",
  localBacktest: "vane.backtest.v1",
  publicBacktest: "vane.backtest.public.v1",
  legacySpy: "vane.market-spy.v1",
} as const;

export const chartDatabase = {name: "vane-charts", version: 1, store: "histories"} as const;

// Browser storage can be blocked or full. Each feature validates its own saved data.
export function readLocal(key: string) {
  try { return localStorage.getItem(key); }
  catch { return null; }
}

export function readLocalJson(key: string): unknown {
  try { return JSON.parse(readLocal(key) ?? "null"); }
  catch { return null; }
}

// Keep existing plain-text preferences compatible. A null value clears the key.
export function saveLocal(key: string, value: string | object | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, typeof value === "string" ? value : JSON.stringify(value));
    return true;
  } catch { return false; }
}
