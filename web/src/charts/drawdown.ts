import type { Indicator, Observation } from "../lib/market";

export type DrawdownPoint = Observation & { peak: number; peakDate: string; close: number };
export type Drawdown = Omit<Indicator, "unit" | "history"> & { unit: "drawdown"; history: DrawdownPoint[] };

type PeakBasis = "equity" | "bitcoin" | "all-time";

export function drawdownSeries(series?: Indicator): Drawdown | undefined {
  return buildSeries(series, series?.id === "btc" ? "bitcoin" : "equity");
}

export function bitcoinAllTime(btc?: Indicator): Drawdown | undefined {
  if (btc?.id !== "btc") return;
  return buildSeries(btc, "all-time");
}

function buildSeries(series: Indicator | undefined, basis: PeakBasis): Drawdown | undefined {
  if (!series || series.unit !== "usd" || series.value === null) return;
  const history = drawdownHistory(series.history, basis);
  const latest = history.at(-1);
  if (!latest || latest.date !== series.as_of) return;
  if (basis !== "equity" && latest.close !== series.value) return;
  const allTime = basis === "all-time";
  return {
    ...series, id: allTime ? "btc_ath" : series.id + "_drawdown",
    label: allTime ? "BTC drawdown · All time" : series.id.toUpperCase() + " drawdown",
    unit: "drawdown", history, value: latest.value, change: null, change_pct: null, note: null,
  };
}

export function drawdownLabel(value: number) {
  return value < 0 && value > -0.005 ? "<0.01% off" : value.toFixed(2) + "%";
}

const windowDays = 52 * 7;
const dayMs = 86_400_000;

/** Equities use session closes. Bitcoin trades daily and uses intraday highs. */
export function drawdownHistory(history: Observation[], basis: PeakBasis = "equity"): DrawdownPoint[] {
  const bitcoin = basis !== "equity";
  const allTime = basis === "all-time";
  const result: DrawdownPoint[] = [];
  const days: number[] = [];
  const highs: { day: number; date: string; value: number }[] = [];
  let start = 0;
  let head = 0;
  let previous = -Infinity;

  for (const { date, value: close, high } of history) {
    if (!Number.isFinite(close) || close <= 0 || !/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    const candidate = bitcoin ? high : close;
    if (candidate == null || !Number.isFinite(candidate) || candidate < close) continue;
    const timestamp = Date.parse(date);
    if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0, 10) !== date) continue;
    const day = timestamp / dayMs;
    if (day <= previous) continue;
    // An all-time high requires the full BTC-USD archive, including its first day.
    if (allTime && (days.length ? day - previous > 1 : date > "2014-09-17")) break;
    if (day - previous > (bitcoin ? 1 : 7)) {
      start = days.length;
      head = highs.length;
    }
    previous = day;
    const cutoff = allTime ? -Infinity : day - windowDays;
    days.push(day);
    while (days[start] <= cutoff) start++;

    // Keep decreasing candidates. Each high enters once, and newer ties win.
    while (head < highs.length && highs[head].day <= cutoff) head++;
    while (highs.length > head && highs[highs.length - 1].value <= candidate) highs.pop();
    highs.push({ day, date, value: candidate });

    if (basis === "bitcoin" && days.length - start < windowDays) continue;
    if (!bitcoin && (days.length - start < 240 || days[start] > cutoff + 4)) continue;
    const { date: peakDate, value: peak } = highs[head];
    result.push({ date, close, peak, peakDate, value: (close - peak) / peak * 100 });
  }
  return result;
}
