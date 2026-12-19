import { validDate } from "../lib/format";
import type { Indicator, Observation } from "../lib/market";

export type DrawdownPoint = Observation & { peak: number; peakDate: string; close: number };
export type Drawdown = Omit<Indicator, "unit" | "history"> & { unit: "drawdown"; history: DrawdownPoint[] };

export function drawdownPct(close: number, peak: number) {
  return 100 * (close - peak) / peak;
}

export function drawdownSeries(series?: Indicator, priorHigh?: Observation): Drawdown | undefined {
  if (!series || (series.unit !== "usd" && series.id !== "spx") || series.value === null) return;
  const history = drawdownHistory(series.history, { bitcoin: series.id === "btc", priorHigh });
  const latest = history.at(-1);
  if (!latest || latest.date !== series.as_of || latest.close !== series.value) return;
  return {
    ...series, id: series.id + "_drawdown", label: series.id.toUpperCase() + " drawdown",
    unit: "drawdown", history, value: latest.value, change: null, change_pct: null, note: null,
  };
}

export function drawdownLabel(value: number) {
  return value < 0 && value > -0.005 ? "<0.01% off" : value.toFixed(2) + "%";
}

/** Use the highest close through each session. Bitcoin uses daily intraday highs. */
export function drawdownHistory(history: Observation[], { bitcoin = false, priorHigh }: {
  bitcoin?: boolean; priorHigh?: Observation;
} = {}): DrawdownPoint[] {
  if (priorHigh && (!validDate(priorHigh.date) || priorHigh.date >= history[0]?.date ||
    !Number.isFinite(priorHigh.value) || priorHigh.value <= 0)) return [];
  const result: DrawdownPoint[] = [];
  let peak = priorHigh?.value ?? 0;
  let peakDate = priorHigh?.date ?? "";
  let previous = "";
  for (const { date, value: close, high } of history) {
    if (date <= previous || !validDate(date) || !Number.isFinite(close) || close <= 0) continue;
    let candidate = close;
    if (bitcoin) {
      // A missing candle or high could hide a record anywhere in the BTC archive.
      if (previous ? Date.parse(date) - Date.parse(previous) !== 86_400_000 : date > "2014-09-17") break;
      if (high == null || !Number.isFinite(high) || high < close) break;
      candidate = high;
    }
    previous = date;
    if (candidate >= peak) {
      peak = candidate;
      peakDate = date;
    }
    result.push({ date, close, peak, peakDate, value: drawdownPct(close, peak) });
  }
  return result;
}
