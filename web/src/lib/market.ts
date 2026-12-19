import { formatDate, signedPct } from "./format";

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
  unit: "usd" | "index" | "percent" | "multiple" | "count";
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
  day_pct: number | null; month_pct: number | null; ytd_pct: number | null;
};
export type MarketSnapshot = {
  as_of: string;
  expected_session?: string;
  indicators: Indicator[];
  sectors: Sector[];
  warnings: string[];
  partial_history?: string[];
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
  return sign + n.toFixed(2) + (series.unit === "multiple" ? "×" : " pts");
}

const monthLabel = new Intl.DateTimeFormat("en-US", { year: "numeric", month: "short", timeZone: "UTC" });
const reading = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function observationDate(date: string | null, monthly = false): string {
  if (!date) return "Date unavailable";
  if (!monthly) return formatDate(date);
  return monthLabel.format(Date.parse(date));
}
export function level(value: number | null, unit: Indicator["unit"]): string {
  if (value == null) return "—";
  if (unit === "count") return value + "/11";
  const digits = reading.format(value);
  return (unit === "usd" ? "$" : "") + digits + (unit === "percent" ? "%" : unit === "multiple" ? "×" : "");
}
