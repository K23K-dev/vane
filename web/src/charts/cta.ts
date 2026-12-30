import { validDate } from "../lib/format";
import type { Indicator, Observation } from "../lib/market";
import { hasSessionGap } from "./equitySessions";

export type CtaPoint = Observation & {
  close: number;
  fast: number;
  medium: number;
  slow: number;
  volatility: number;
  crossover: number;
};
type CtaSeries = Omit<Indicator, "history"> & {
  id: "cta";
  unit: "index";
  value: number;
  history: CtaPoint[];
};

const horizons = [63, 126, 252] as const;
export const ctaPreviewCloses = horizons[2] + 28;
const volWindow = 63;
const targetVol = .15;

function crossover(rows: Observation[], end: number) {
  // Center both averages on today's close so a flat market gives exactly zero.
  let sum = 0;
  let fast = 0;
  for (let offset = 0; offset < 120; offset++) {
    sum += rows[end - offset].value - rows[end].value;
    if (offset === 19) fast = sum / 20;
  }
  const slow = sum / 120;
  // A rounding error in either sum must not turn a tie into a 25-point signal.
  const tolerance = 120 * Number.EPSILON * Math.max(rows[end].value, Math.abs(fast), Math.abs(slow));
  return Math.abs(fast - slow) <= tolerance ? 0 : Math.sign(fast - slow);
}

export function ctaSeries(spx?: Indicator): CtaSeries | undefined {
  if (spx?.id !== "spx" || spx.unit !== "index") return;
  const rows = spx.history;
  const last = rows.at(-1);
  if (rows.length <= horizons[2] || last?.date !== spx.as_of || last?.value !== spx.value) return;

  const squared: number[] = [];
  const history: CtaPoint[] = [];
  const times = rows.map(row => Date.parse(row.date));
  let start = 0;
  for (let i = 0; i < rows.length; i++) {
    const {date, value: close} = rows[i];
    if (!validDate(date) || (i && date <= rows[i - 1].date) || !Number.isFinite(close) || close <= 0) return;
    if (i && hasSessionGap(times[i - 1], times[i])) {
      history.length = 0;
      start = i;
    }
    if (i > start) squared[i] = Math.log(close / rows[i - 1].value) ** 2;
    // Earlier closes still contribute to the first visible score.
    if (i - start < horizons[2] || date < "2000-01-01") continue;
    // Check each window against the same minimum of 235 closes/year as
    // Signals. Repeated short gaps can otherwise turn weekly changes into daily returns.
    if (horizons.some(n => times[i] - times[i - n] > 365.25 * 86_400_000 * n / 235)) {
      history.length = 0;
      continue;
    }

    // Sum the same window in the same order for both the preview and full history.
    let sum = 0;
    for (let j = i - volWindow + 1; j <= i; j++) sum += squared[j];
    const daily = Math.sqrt(sum / volWindow);
    const annual = daily * Math.sqrt(252);
    if (!Number.isFinite(annual)) return;
    const returns = horizons.map(n => close / rows[i - n].value);
    const [fast, medium, slow] = returns.map(ratio => (ratio - 1) * 100);
    if (![fast, medium, slow].every(Number.isFinite)) return;

    let trend = 0;
    for (const [k, ratio] of returns.entries()) {
      const move = Math.log(ratio);
      const signal = daily ? move / (daily * Math.sqrt(horizons[k])) : Math.sign(move);
      trend += Math.max(-1, Math.min(1, signal));
    }
    const size = annual > targetVol ? targetVol / annual : 1;
    const cross = crossover(rows, i);
    // The three momentum signals and the crossover carry equal weight.
    const score = (trend + cross) / 4;
    if (!Number.isFinite(score)) return;
    history.push({date, close, fast, medium, slow, volatility: annual * 100, value: 100 * size * score,
      crossover: cross});
  }
  const latest = history.at(-1);
  if (!latest) return;
  const {value} = latest;
  const prior = history.at(-2);
  return {
    id: "cta", label: "CTA positioning", unit: "index", history, value, as_of: spx.as_of,
    change: prior ? value - prior.value : null, change_pct: null,
    source: spx.source, source_url: spx.source_url, note: null,
  };
}
