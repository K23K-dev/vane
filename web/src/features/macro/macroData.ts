import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { validDate } from "../../lib/format";
import { pollVisible, recentlyLoaded } from "../../lib/refresh";
import { useTabCache } from "../../lib/tabCache";

export const metrics = {
  cpi: ["CPI", "Year over year"],
  core: ["Core CPI", "Year over year"],
  unemployment: ["Unemployment", "Jobless rate"],
  payrolls: ["Payrolls", "Monthly change"],
  fedfunds: ["Fed funds", "Monthly average"],
  treasury10y: ["10Y Treasury", "Monthly average"],
  treasury2y: ["2Y Treasury", "Monthly average"],
  m2_growth: ["M2 growth", "Year over year"],
  m2: ["M2 supply", "Monthly balance"],
  gdp: ["Real GDP", "Year over year"],
  production: ["Industrial output", "Year over year"],
  sahm: ["Sahm rule", "Revised data"],
  spread: ["Yield curve", "10Y minus 2Y"],
} as const;
export type Metric = keyof typeof metrics;
type SeriesId = Metric | "recession";
type MacroPayload = {as_of: string; stale: boolean; series: Record<SeriesId, [string, number][]>};
export type MacroSnapshot = {
  asOf: string;
  stale: boolean;
  series: Record<SeriesId, Map<number, number>>;
  latest: Record<Metric, number>;
};

// Integer months keep missing readings and year-ago comparisons aligned.
function parseSnapshot(raw: MacroPayload) {
  if (!Number.isFinite(Date.parse(raw.as_of)) || typeof raw.stale !== "boolean") throw new Error("Invalid snapshot");
  const series = {} as MacroSnapshot["series"];
  const latest = {} as MacroSnapshot["latest"];
  for (const id of [...Object.keys(metrics), "recession"] as SeriesId[]) {
    const points = new Map<number, number>();
    let last = 0;
    for (const [date, value] of raw.series[id]) {
      const month = Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7)) - 1;
      if (!validDate(date) || !Number.isFinite(value) || month <= last) throw new Error("Invalid observation");
      // FRED stamps GDP at quarter start. Place each observation at the quarter end.
      points.set(id === "gdp" ? month + 2 : month, value);
      last = month;
    }
    if (!points.size) throw new Error("Missing series");
    series[id] = points;
    if (id !== "recession") latest[id] = id === "gdp" ? last + 2 : last;
  }
  return {asOf: raw.as_of, stale: raw.stale, series, latest};
}

export function useMacro() {
  const cache = useTabCache();
  const [data, setData] = useState(cache.macro?.data);
  const [loading, setLoading] = useState(!data);
  const [failed, setFailed] = useState(false);
  const [revision, refresh] = useState(0);
  useEffect(() => pollVisible(async (signal, background) => {
    const saved = cache.macro;
    if ((!revision || background) && saved && recentlyLoaded(saved.received, saved.data.stale ? 300_000 : 3600_000)) return;
    setLoading(true);
    try {
      const raw = await fetchJson<MacroPayload>("/api/macro", signal);
      if (signal.aborted) return;
      const next = parseSnapshot(raw);
      cache.macro = { data: next, received: Date.now() };
      setData(next);
      setFailed(false);
    } catch {
      if (!signal.aborted) setFailed(true);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }), [cache, revision]);
  return {data, loading, failed, refresh: () => refresh(n => n + 1)};
}

const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function period(month: number, quarterly = false) {
  const part = quarterly ? "Q" + (Math.floor(month % 12 / 3) + 1) : months[month % 12];
  return part + " " + Math.floor(month / 12);
}

// A month inside a quarter can only be compared to the previous completed quarter.
export function observationMonth(id: Metric, month: number) {
  return id === "gdp" ? month - (month + 1) % 3 : month;
}

export function changeLabel(id: Metric, current?: number, previous?: number) {
  if (current == null || previous == null) return;
  const difference = current - previous;
  const sign = difference < 0 ? "−" : difference > 0 ? "+" : "";
  const magnitude = Math.abs(difference);
  if (id === "m2") return sign + "$" + Number(magnitude.toFixed(1)) + "B";
  if (id === "payrolls") return sign + Number(magnitude.toFixed(1)) + "K";
  if (Math.round(magnitude * 100) === 0) return "0.00 pp";
  return sign + magnitude.toFixed(2) + " pp";
}

export function displayValue(id: Metric, value?: number, axis = false) {
  if (value == null) return "—";
  const short = (n: number) => axis ? String(+n.toFixed(2)) : n.toFixed(2);
  if (id === "m2") return "$" + short(value / 1000) + "T";
  if (id === "payrolls") {
    if (value === 0) return "0";
    const sign = !axis && value > 0 ? "+" : "";
    return sign + (Math.abs(value) >= 1000 ? short(value / 1000) + "M" : +value.toFixed(1) + "K");
  }
  if (id === "spread" || id === "sahm") return short(value) + (axis ? "" : " pp");
  return short(value) + "%";
}
