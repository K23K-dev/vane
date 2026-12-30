import { formatDate, shortMonth, signedPct } from "./format";

export type Observation = {
  date: string;
  value: number;
  rating?: string;
  open?: number;
  high?: number;
  low?: number;
};
export type Indicator = {
  id: string;
  label: string;
  unit: "usd" | "index" | "percent" | "multiple" | "count" | "ratio";
  value: number | null;
  rating?: string;
  as_of: string | null;
  change: number | null;
  change_pct: number | null;
  history: Observation[];
  source: string;
  source_url: string;
  note: string | null;
};
export type Sector = {
  ticker: string; name: string; as_of: string | null;
  previous_session?: string | null;
  day_pct: number | null; month_pct: number | null; ytd_pct: number | null;
};
export type MarketSnapshot = {
  as_of: string;
  expected_session?: string;
  refresh_at?: string;
  stale_monthly?: string[];
  indicators: Indicator[];
  sectors: Sector[];
  warnings: string[];
  partial_history?: string[];
  history_start?: Record<string, string>;
  prior_highs?: Record<string, Observation>;
  intraday_enabled?: boolean;
};

export function sentimentLabel(rating?: string) {
  return rating ? rating.charAt(0).toUpperCase() + rating.slice(1) : "—";
}

export function changeLabel(series: Indicator) {
  const n = series.change;
  if (n == null) return "—";
  const sign = n > 0 ? "+" : "";
  if (series.unit === "count") return sign + n + (Math.abs(n) === 1 ? " sector" : " sectors");
  if (series.unit === "percent") return sign + Math.round(n * 100) + " bp";
  if (series.unit === "usd") return signedPct(series.change_pct);
  if (series.unit === "ratio") return sign + n.toFixed(2);
  return sign + n.toFixed(2) + (series.unit === "multiple" ? "×" : " pts");
}

const quoteDigits = { minimumFractionDigits: 2, maximumFractionDigits: 2 };
const reading = new Intl.NumberFormat("en-US", quoteDigits);
// Use the same decimal rounding in the compact OHLC row, including half-cent trades.
export const candlePrice = new Intl.NumberFormat("en-US", {...quoteDigits, useGrouping: false}).format;

export function observationDate(date: string | null, monthly = false): string {
  if (!date) return "Date unavailable";
  return monthly ? shortMonth.format(Date.parse(date)) : formatDate(date);
}
export function level(value: number | null, unit: Indicator["unit"]): string {
  if (value == null) return "—";
  if (unit === "count") return value + "/11";
  const digits = reading.format(value);
  return (unit === "usd" ? "$" : "") + digits + (unit === "percent" ? "%" : unit === "multiple" ? "×" : "");
}
