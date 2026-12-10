import { fetchJson } from "./api";

export type Observation = { date: string; value: number };
export type Indicator = {
  id: string;
  label: string;
  unit: "usd" | "index" | "percent" | "multiple";
  value: number | null;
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
export type MarketSnapshot = { as_of: string; indicators: Indicator[]; sectors: Sector[]; warnings: string[] };

export async function getMarket(signal: AbortSignal): Promise<MarketSnapshot> {
  return await fetchJson("/api/market", signal) as MarketSnapshot;
}
export function signedPct(value: number | null | undefined): string {
  if (value == null) return "—";
  return (value > 0 ? "+" : "") + value.toFixed(2) + "%";
}
export function observationDate(date: string | null, monthly = false): string {
  if (!date) return "Date unavailable";
  return new Date(date.slice(0, 10) + "T12:00:00Z").toLocaleDateString("en-US", {
    year: "numeric", month: "short", day: monthly ? undefined : "numeric", timeZone: "UTC",
  });
}
export function level(value: number | null, unit: Indicator["unit"]): string {
  if (value == null) return "—";
  const digits = value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (unit === "usd" ? "$" : "") + digits + (unit === "percent" ? "%" : unit === "multiple" ? "×" : "");
}
