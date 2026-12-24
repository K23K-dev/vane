import { hasPrices } from "../../charts/candles";
import { monthIndex } from "../../lib/format";
import type { Observation } from "../../lib/market";
import { yearsBefore } from "../../lib/returns";

export const fractalYears = 30;

export function fractalStart(history: Observation[]) {
  const cutoff = yearsBefore(history.at(-1)!.date, fractalYears);
  return history.findIndex(point => point.date >= cutoff);
}

export type RateDirection = "rising" | "steady" | "falling";
type Match = { end: number; gap: number; rates?: RateDirection };

// Macro uses zero-based calendar months. Only use the two completed months
// six months apart, never the partial month containing a match.
export function rateDirection(date: string, fedFunds?: ReadonlyMap<number, number>): RateDirection | undefined {
  if (!fedFunds) return;
  const month = monthIndex(date) - 1;
  const recent = fedFunds.get(month);
  const earlier = fedFunds.get(month - 6);
  if (recent == null || earlier == null) return;
  // Avoid rounding a 25 bp move down due to floating-point subtraction.
  const change = Number((recent - earlier).toFixed(8));
  return change >= .25 ? "rising" : change <= -.25 ? "falling" : "steady";
}

// Reserve about a third of the timeline for the outcome, rounding the
// half-window up to a whole trading month. The session scale stays uniform.
export function lookahead(sessions: number) {
  const month = 21;
  return month * Math.ceil(sessions / (2 * month));
}

export const move = (price: number, base: number) => (price / base - 1) * 100;

// Both paths start at the previous close. Equal weights on the four prices
// preserve the size of a drawdown, gaps, and the shapes of bodies and wicks.
function pathGap(history: Observation[], end: number, sessions: number, candles: boolean) {
  const latest = history.length - 1;
  const base = history[end - sessions].value;
  const currentBase = history[latest - sessions].value;
  let squared = 0;
  for (let i = 0; i < sessions; i++) {
    const a = history[end - i], b = history[latest - i];
    squared += (a.value / base - b.value / currentBase) ** 2;
    if (candles) {
      squared += (a.open! / base - b.open! / currentBase) ** 2
        + (a.high! / base - b.high! / currentBase) ** 2
        + (a.low! / base - b.low! / currentBase) ** 2;
    }
  }
  return 100 * Math.sqrt(squared / (sessions * (candles ? 4 : 1)));
}

export function findFractals(history: Observation[], sessions: number,
  fedFunds?: ReadonlyMap<number, number>, preferRates = true) {
  const latest = history.length - 1;
  const start = latest - sessions;
  const candles = start >= 0 && history.slice(start + 1).every(hasPrices);
  const currentRates = latest >= 0 ? rateDirection(history[latest].date, fedFunds) : undefined;
  const matches: Match[] = [];
  if (start <= sessions) return {matches, candles, currentRates};

  // The starting close and every session in the pattern must fit the last 30 years.
  const first = fractalStart(history);
  let fullBars = 0;
  for (let end = first + 1; end < start; end++) {
    fullBars = hasPrices(history[end]) ? fullBars + 1 : 0;
    if (end - first < sessions || (candles && fullBars < sessions)) continue;
    matches.push({end, gap: pathGap(history, end, sessions, candles), rates: rateDirection(history[end].date, fedFunds)});
  }
  // Rate direction affects rank without changing the price gap.
  const priority = (m: Match) => preferRates && currentRates && m.rates === currentRates ? 1 : 0;
  matches.sort((a, b) => priority(b) - priority(a) || a.gap - b.gap || b.end - a.end);

  // Retain the best occurrence before suppressing overlapping lookbacks.
  const covered = new Uint8Array(start);
  const distinct = matches.filter(({end}) => {
    if (covered[end]) return false;
    covered.fill(1, end - sessions + 1, end + sessions);
    return true;
  });
  return {matches: distinct, candles, currentRates};
}

export function laterReturn(history: Observation[], end: number, sessions: number, horizon: number) {
  // Don't let an old outcome include any part of the pattern being matched.
  if (end + horizon >= history.length - 1 - sessions) return;
  return move(history[end + horizon].value, history[end].value);
}
