import { formatDate } from "../../lib/format";
import { hosted } from "../backtest/publicFunds";
import { fullyAllocated, validWeight, type Config } from "../backtest/simulate";
import type { Plan } from "./project";
import type { ReturnHistory } from "./useReturns";
import { tick } from "./format";

export type Holding = {symbol: string; weight: string; custom?: string};
export type Inputs = Record<keyof Plan, string>;
export type ProjectionSession = {
  inputs: Inputs;
  rows: Holding[];
  period: number;
  rebalance: Config["rebalance"];
  real: boolean;
  source: string;
  mode: "growth" | "ticker";
  showGoal: boolean;
};

export function example(): ProjectionSession {
  return {
    inputs: {initial: "10000", monthly: "500", years: "20", increase: "0", inflation: "2.5", goal: "250000"},
    rows: [
      {symbol: "VOO", weight: "50"},
      // JAAA has no history in the public archive. Start it flat until edited.
      {symbol: "JAAA", weight: "50", custom: hosted ? "0" : undefined},
    ],
    period: 5, rebalance: "annually", real: false, source: "", mode: "growth", showGoal: true,
  };
}

const colors = [
  "#53ce9e", "#ddc49b", "#91bdda", "#d49180", "#b4a0de",
  "#9ac980", "#e4afc8", "#6ab4b3", "#c9c892", "#b0afb8",
];

export function numberOf(value: string) {
  return value.trim() ? Number(value) : NaN;
}

export function planOf(inputs: Inputs): Plan {
  return Object.fromEntries(Object.entries(inputs).map(([key, text]) => [key, numberOf(text)])) as Plan;
}

export function weightError(rows: Holding[]) {
  const weights = rows.map(row => numberOf(row.weight));
  if (!weights.every(validWeight)) return "Enter a weight above 0% and up to 100% for each ticker.";
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  if (!fullyAllocated(total)) return "Weights total " + Number(total.toFixed(3)) + "%. Adjust to 100%.";
}

// Round cumulative allocations so the displayed weights still add up to 100%.
export function allocate(rows: Holding[], add?: string, equal = false): Holding[] {
  const total = rows.reduce((sum, row) => sum + Number(row.weight), 0);
  const even = equal || rows.some(row => !validWeight(Number(row.weight)));
  const budget = add ? 10000 - Math.round(10000 / (rows.length + 1)) : 10000;
  let cumulative = 0, previous = 0;
  const result = rows.map((row, index) => {
    cumulative += even ? 1 / rows.length : Number(row.weight) / total;
    // Give each position at least one basis point, including those still to come.
    const remaining = rows.length - index - 1;
    const end = Math.min(budget - remaining, Math.max(previous + 1, Math.round(cumulative * budget)));
    const weight = String((end - previous) / 100);
    previous = end;
    return {...row, weight};
  });
  if (add) result.push({symbol: add, weight: String((10000 - budget) / 100)});
  return result;
}

export function historyDates(history: ReturnHistory) {
  if (!history.start || !history.end) return "";
  return (history.archive ? "Archive · " : "") + formatDate(history.start) + " – " + formatDate(history.end);
}

export function resolveRates(rows: Holding[], histories: Record<string, ReturnHistory>) {
  return rows.map((row, i) => {
    const history = histories[row.symbol] ?? {cagr: null, loading: true};
    const unavailable = history.cagr == null || Math.abs(history.cagr) > 50;
    const linked = row.custom === undefined && !unavailable;
    const value = row.custom ?? (linked ? history.cagr!.toFixed(2) : "");
    const rate = numberOf(value);
    const pending = history.loading && row.custom === undefined;
    const invalid = !Number.isFinite(rate) || Math.abs(rate) > 50;
    const error = invalid && !pending ? tick(row.symbol) + " needs a projected CAGR from −50% to 50%." : "";
    return {
      symbol: row.symbol, color: colors[i], weight: numberOf(row.weight),
      history, linked, value, rate, unavailable, pending, error,
    };
  });
}

export type Series = ReturnType<typeof resolveRates>[number];
