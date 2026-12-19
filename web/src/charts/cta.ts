import { validDate } from "../lib/format";
import type { Indicator, Observation } from "../lib/market";

export type CtaPoint = Observation & {
  close: number;
  fast: number;
  medium: number;
  slow: number;
  volatility: number;
  crossover?: number;
};
export type CtaSeries = Omit<Indicator, "history"> & {
  id: "cta";
  unit: "index";
  value: number;
  history: CtaPoint[];
};

const originalHorizons = [21, 63, 126] as const;
const longerHorizons = [63, 126, 252] as const;
export const ctaPreviewCloses = longerHorizons[2] + 28;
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
  return Math.sign(fast - sum / 120);
}

// The preview and chart both use the combined model. Keep the other two for comparisons.
export function ctaSeries(spx?: Indicator, model: "original" | "longer" | "combined" = "combined"): CtaSeries | undefined {
  if (spx?.id !== "spx" || spx.unit !== "index") return;
  const horizons = model === "original" ? originalHorizons : longerHorizons;
  const rows = spx.history;
  const last = rows.at(-1);
  if (rows.length <= horizons[2] || last?.date !== spx.as_of || last?.value !== spx.value) return;

  const squared: number[] = [];
  const history: CtaPoint[] = [];
  for (let i = 0; i < rows.length; i++) {
    const {date, value: close} = rows[i];
    if (!validDate(date) || (i && date <= rows[i - 1].date) || !Number.isFinite(close) || close <= 0) return;
    if (i) squared[i] = Math.log(close / rows[i - 1].value) ** 2;
    if (i < horizons[2]) continue;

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
    const cross = model === "combined" ? crossover(rows, i) : undefined;
    // Give each momentum horizon and the optional crossover one equal vote.
    const score = cross === undefined ? trend / horizons.length : (trend + cross) / 4;
    if (!Number.isFinite(score)) return;
    history.push({date, close, fast, medium, slow, volatility: annual * 100, value: 100 * size * score,
      ...(cross === undefined ? {} : { crossover: cross })});
  }
  const {value} = history.at(-1)!;
  const prior = history.at(-2);
  return {
    id: "cta", label: "CTA positioning", unit: "index", history, value, as_of: spx.as_of,
    change: prior ? value - prior.value : null, change_pct: null,
    source: spx.source, source_url: spx.source_url, note: null,
  };
}
