import type { Indicator, Observation } from "./market";

export type DrawdownPoint = Observation & { peak: number; peakDate: string; close: number };
export type Drawdown = Omit<Indicator, "unit" | "history"> & { unit: "drawdown"; history: DrawdownPoint[] };

export function drawdownSeries(etf?: Indicator): Drawdown | undefined {
  if (!etf || etf.unit !== "usd" || etf.value === null) return;
  const history = drawdownHistory(etf.history);
  const latest = history.at(-1);
  if (!latest || latest.date !== etf.as_of) return;
  return {
    ...etf, id: etf.id + "_drawdown", label: etf.id.toUpperCase() + " drawdown", unit: "drawdown",
    history, value: latest.value, change: null, change_pct: null, note: null,
  };
}

export function drawdownLabel(value: number) {
  return value < 0 && value > -0.005 ? "<0.01% off" : value.toFixed(2) + "%";
}

const windowDays = 52 * 7;
const dayMs = 86_400_000;

/** Percentage below the trailing 52-week closing high, for ascending daily prices. */
export function drawdownHistory(history: Observation[]): DrawdownPoint[] {
  const result: DrawdownPoint[] = [];
  const days: number[] = [];
  const highs: { day: number; date: string; value: number }[] = [];
  let start = 0;
  let head = 0;
  let previous = -Infinity;

  for (const { date, value: close } of history) {
    if (!Number.isFinite(close) || close <= 0 || !/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    const timestamp = Date.parse(date);
    if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0, 10) !== date) continue;
    const day = timestamp / dayMs;
    if (day <= previous) continue;
    // A missing week can hide the peak. Rebuild coverage from the next valid close.
    if (day - previous > 7) {
      start = days.length;
      head = highs.length;
    }
    previous = day;
    const cutoff = day - windowDays;
    days.push(day);
    while (days[start] <= cutoff) start++;

    // Keep decreasing candidates. Each close enters once, and newer ties win.
    while (head < highs.length && highs[head].day <= cutoff) head++;
    while (highs.length > head && highs[highs.length - 1].value <= close) highs.pop();
    highs.push({ day, date, value: close });

    // Allow a long weekend at the window boundary and reject sparse histories.
    if (days.length - start < 240 || days[start] > cutoff + 4) continue;
    const { date: peakDate, value: peak } = highs[head];
    result.push({ date, close, peak, peakDate, value: (close - peak) / peak * 100 });
  }
  return result;
}
