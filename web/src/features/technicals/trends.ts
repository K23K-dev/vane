import type { Bar, Swing, Trend } from "./types";

// Scale each test by the previous 14 sessions' average true range. A gap
// through a line shouldn't inflate its own allowance for a breach.
function dailyRanges(bars: Bar[], start: number, end: number) {
  const ranges: number[] = [], averages: number[] = [];
  let sum = 0;
  for (let i = start; i <= end; i++) {
    const {high, low, close} = bars[i];
    const previous = i === start ? close : bars[i - 1].close;
    ranges[i] = Math.max(high, previous) - Math.min(low, previous);
    averages[i] = i === start ? ranges[i] : sum / Math.min(14, i - start);
    sum += ranges[i];
    if (i - start >= 14) sum -= ranges[i - 14];
  }
  return averages;
}

function swingPivots(start: number, end: number, ranges: number[], wick: (i: number) => number, sign: number) {
  const pivots: number[] = [];
  // Require three bars on either side and a visible reversal after the
  // extreme. Count a flat top or bottom only once, at its first bar.
  for (let i = start + 3; i <= end - 3; i++) {
    let reversal = 0;
    for (let j = 1; j <= 3; j++) {
      const before = sign * (wick(i - j) - wick(i));
      const after = sign * (wick(i + j) - wick(i));
      if (before <= 0 || after < 0) {
        reversal = 0;
        break;
      }
      reversal = Math.max(reversal, after);
    }
    if (reversal > .5 * ranges[i]) pivots.push(i);
  }
  return pivots;
}

// A pivot becomes observable three sessions after its wick. Keep earlier
// pivots intact, even when the next one is on the same side.
export function swingHistory(bars: Bar[]) {
  const end = bars.length - 1;
  const ranges = dailyRanges(bars, 0, end);
  const highs = new Set(swingPivots(0, end, ranges, i => bars[i].high, -1));
  const lows = new Set(swingPivots(0, end, ranges, i => bars[i].low, 1));
  const points: Swing[] = [];
  for (let index = 3; index <= end - 3; index++) {
    // Daily candles can't tell us the order of two extremes on the same bar.
    if (highs.has(index) === lows.has(index)) continue;
    const side = highs.has(index) ? "high" : "low";
    points.push({index, side, price: bars[index][side]});
  }
  return {bars, points, ranges};
}

export type SwingHistory = ReturnType<typeof swingHistory>;

function bestLine(bars: Bar[], start: number, end: number, ranges: number[], side: Trend["side"]) {
  const sign = side === "Support" ? 1 : -1;
  const wick = (i: number) => sign === 1 ? bars[i].low : bars[i].high;
  const pivots = swingPivots(start, end, ranges, wick, sign);
  const maxGap = 4 * ranges[end];
  let best: Trend | undefined, bestScore = -Infinity;
  for (let b = pivots.length - 1; b > 0; b--) {
    const last = pivots[b], age = end - last;
    if (age > 63) break;
    for (let a = 0; a < b; a++) {
      const first = pivots[a], span = last - first;
      if (span < Math.max(12, age)) break;
      const from = wick(first), slope = (wick(last) - from) / span;
      const line = (i: number) => from + slope * (i - first);
      const to = line(end), gap = sign * (bars[end].close - to);
      if (to <= 0 || gap < 0 || gap > maxGap) continue;

      const anchors = [first];
      for (let k = a + 1; k < b; k++) {
        const i = pivots[k];
        if (Math.abs(wick(i) - line(i)) <= .3 * ranges[i]) anchors.push(i);
      }
      anchors.push(last);
      // A pair of turns must span a month and only justifies a short extension.
      if (anchors.length === 2 && (span < 21 || age > Math.min(21, span / 3))) continue;
      if (best && anchors.length < best.anchors.length) continue;

      // Allow a small wick through the line, but reject a deep spike or
      // closes that collectively break it by a fifth of a daily range.
      let breach = 0;
      for (let i = first; i <= end; i++) {
        const price = line(i);
        if (sign * (price - wick(i)) > .6 * ranges[i]) {
          breach = Infinity;
          break;
        }
        const beyond = sign * (price - bars[i].close);
        if (beyond > 0) breach += beyond / ranges[i];
        if (breach > .2) break;
      }
      if (breach > .2) continue;
      // Break ties in the touch count by span, recency, proximity and fit.
      const score = span / (span + 42) - age / 63 - gap / maxGap - breach / .2;
      if (!best || anchors.length > best.anchors.length || score > bestScore) {
        bestScore = score;
        best = {side, start: first, end, from, to, anchors};
      }
    }
  }
  return best;
}

export function trendLines(bars: Bar[], start: number, end: number): Trend[] {
  if (start < 0 || end >= bars.length || end - start < 18) return [];
  const ranges = dailyRanges(bars, start, end);
  if (!(ranges[end] > 0)) return [];
  const support = bestLine(bars, start, end, ranges, "Support");
  const resistance = bestLine(bars, start, end, ranges, "Resistance");
  return [support, resistance].filter((line): line is Trend => !!line);
}
