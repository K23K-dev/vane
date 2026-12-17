import { dailyRanges } from "./trends";
import type { Bar, Reversal, Swing } from "./types";

function extreme(bars: Bar[], a: number, b: number, side: Swing["side"]) {
  let best = a;
  for (let i = a + 1; i <= b; i++) {
    if (side === "high" ? bars[i].high > bars[best].high : bars[i].low < bars[best].low) best = i;
  }
  return best;
}

// Reject a sideways range with another major reversal hidden in one leg.
function cleanLeg(bars: Bar[], a: Swing, b: Swing) {
  const sign = b.side === "high" ? 1 : -1;
  const height = sign * (b.price - a.price);
  let best = -Infinity;
  for (let i = a.index; i <= b.index; i++) {
    const price = sign * bars[i].close;
    best = Math.max(best, price);
    if (best - price > .5 * height) return false;
  }
  return true;
}

// Mirror bottoms so a higher signed price always means a more pronounced peak.
function shape(bars: Bar[], points: Map<number, Swing>, left: Swing, right: Swing, range: number) {
  const start = left.index, pivot = right.index, span = pivot - start;
  const top = left.side === "high", sign = top ? 1 : -1;
  const gap = Math.abs(left.price - right.price), price = (left.price + right.price) / 2;
  if (start < 10 || span < 12 || gap > .03 * price) return;

  // A reversal needs an incoming trend. The first shoulder should be a
  // fresh two-week extreme after a move of at least 5% and three ranges.
  let advance = 0;
  for (let i = start - 1; i >= Math.max(0, start - 40); i--) {
    if (i > start - 10 && sign * (bars[i][left.side] - left.price) > 0) return;
    if (i <= start - 10) advance = Math.max(advance, sign * (bars[start].close - bars[i].close));
  }
  if (advance < Math.max(.05 * left.price, 3 * range)) return;

  // Use the actual extremes between the outer pivots. Never skip a larger
  // wick to find a better fit, or use an extreme that's not a confirmed turn.
  const valley = top ? "low" : "high";
  const peak = extreme(bars, start, pivot, left.side);
  const head = peak !== start && peak !== pivot;
  const first = extreme(bars, start, head ? peak : pivot, valley);
  const last = head ? extreme(bars, peak, pivot, valley) : first;
  const turns = head ? [start, first, peak, last, pivot] : [start, first, pivot];
  const middle = head ? peak : first;
  if (middle - start < span / 4 || pivot - middle < span / 4 || (head && span < 16)) return;
  if (extreme(bars, start, first, left.side) !== start || extreme(bars, last, pivot, left.side) !== pivot) return;
  let previous = left;
  for (let j = 1; j < turns.length; j++) {
    const point = points.get(turns[j]);
    if (point?.side !== (j % 2 ? valley : left.side)) return;
    if (point.index - previous.index < (head ? 3 : 4) || !cleanLeg(bars, previous, point)) return;
    previous = point;
  }

  const from = bars[first][valley], to = bars[last][valley];
  const depth = Math.min(sign * (left.price - from), sign * (right.price - to));
  if (depth < Math.max(.04 * price, 2 * range) || gap > .4 * depth) return;
  if (head) {
    const lift = sign * bars[peak][left.side] - Math.max(sign * left.price, sign * right.price);
    if (lift < Math.max(range, .25 * depth) || Math.abs(to - from) > .5 * depth) return;
  }

  const kind: Reversal["kind"] = head
    ? top ? "Head and shoulders" : "Inverse head and shoulders"
    : top ? "Double top" : "Double bottom";
  const detail = `${(100 * gap / price).toFixed(1)}% ${head ? "shoulder" : top ? "peak" : "trough"} gap`;
  const slope = head ? (to - from) / (last - first) : 0;
  const level = (i: number) => from + slope * (i - first);
  const ready = pivot + 3;
  const expiry = pivot + Math.min(30, span);
  if (level(expiry) <= 0 || sign * (right.price - level(expiry)) <= 0) return;
  // A break during the three confirming sessions is already in the past.
  for (let i = first; i <= ready; i++) {
    if (sign * (bars[i].close - level(i)) < 0) return;
  }
  return {kind, start, pivot, turns, detail, invalidation: bars[peak][left.side], first, from, level, sign, expiry};
}

export function reversals(bars: Bar[], points: Swing[]): Reversal[] {
  const matches: Reversal[] = [];
  const ranges = dailyRanges(bars, 0, bars.length - 1);
  const turns = new Map(points.map(point => [point.index, point]));
  const earliest = {high: 0, low: 0};
  for (let b = 0; b < points.length; b++) {
    const right = points[b], ready = right.index + 3;
    if (ready >= bars.length) break;
    for (let a = b - 1; a >= 0; a--) {
      const left = points[a], span = right.index - left.index;
      if (span > 84 || left.index < earliest[right.side]) break;
      if (left.side !== right.side) continue;
      const setup = shape(bars, turns, left, right, (ranges[left.index] + ranges[right.index]) / 2);
      if (!setup) continue;

      const {first, from, level, sign, expiry, ...pattern} = setup;
      let end = ready, status: Reversal["status"] = "Forming";
      while (end < expiry && end + 1 < bars.length) {
        end++;
        if (sign * (bars[end].close - level(end)) < 0) status = "Breakout";
        else if (sign * (bars[end].close - pattern.invalidation) > 0) status = "Failed";
        if (status !== "Forming") break;
      }
      if (end < expiry || status !== "Forming") {
        const trigger = level(end);
        matches.push({...pattern, status, trigger, end, neckline: {start: first, end, from, to: trigger}});
      }
      // The first confirmed shape owns its interval, including timeouts.
      earliest[right.side] = end;
      break;
    }
  }
  return matches.sort((a, b) => b.end - a.end || b.start - a.start);
}
