import { dailyRanges } from "./trends";
import type { Bar, Contraction, Swing } from "./types";

const slope = (a: Swing, b: Swing) => (b.price - a.price) / (b.index - a.index);

// For alternating turns A-B-C-D, draw A-C and B-D. Choose the outermost
// wick on each rail, requiring both pairs to span at least half the setup.
function boundaries(points: Swing[], first: number, last: number, range: number) {
  const a = points[first], d = points[last];
  const span = d.index - a.index;
  const gap = Math.max(3, span / 10);
  const sign = a.side === "high" ? 1 : -1;
  let b: Swing | undefined, c: Swing | undefined;
  for (let i = first + 1; i < last; i++) {
    const p = points[i];
    if (p.index - a.index < gap || d.index - p.index < gap) continue;
    if (p.side === d.side && d.index - p.index >= span / 2) {
      if (!b || sign * slope(p, d) > sign * slope(b, d)) b = p;
    }
    if (p.side === a.side && p.index - a.index >= span / 2) {
      if (!c || sign * slope(a, p) > sign * slope(a, c)) c = p;
    }
  }
  if (!b || !c || c.index - b.index < gap) return;
  // In a steep trend, alternating wick labels need not be real pullbacks.
  if (Math.min(sign * (a.price - b.price), sign * (c.price - b.price), sign * (c.price - d.price)) < range) return;
  const ac = slope(a, c), bd = slope(b, d);
  const left = (i: number) => a.price + ac * (i - a.index);
  const right = (i: number) => d.price + bd * (i - d.index);
  return sign > 0 ? {upper: left, lower: right} : {upper: right, lower: left};
}

function classify(topMove: number, bottomMove: number, width: number): Contraction["kind"] {
  // A level edge can drift up to a tenth of the opening width.
  if (Math.abs(topMove) <= width * .1) return "Ascending triangle";
  if (Math.abs(bottomMove) <= width * .1) return "Descending triangle";
  if (topMove > 0) return "Rising wedge";
  if (bottomMove < 0) return "Falling wedge";
  return "Symmetrical triangle";
}

export function contractions(bars: Bar[], points: Swing[]): Contraction[] {
  const matches: Contraction[] = [];
  const ranges = dailyRanges(bars, 0, bars.length - 1);
  // Process the last anchor in confirmation order. Prefer the widest span
  // available that day and keep its rails fixed until a close or timeout.
  let first = 0, earliest = 0;
  for (let d = 3; d < points.length; d++) {
    const pivot = points[d].index, ready = pivot + 3;
    if (ready >= bars.length) break;
    if (pivot - earliest < 15 || !(ranges[pivot] > 0)) continue;
    while (points[first].index < Math.max(earliest, pivot - 126)) first++;
    for (let a = first; a <= d - 3; a++) {
      const start = points[a].index, span = pivot - start;
      if (span < 15) break;
      if (points[a].side === points[d].side) continue;
      const lines = boundaries(points, a, d, ranges[pivot]);
      if (!lines) continue;
      const {upper, lower} = lines;
      const width = upper(start) - lower(start);
      if (lower(start) <= 0 || width < 3 * ranges[pivot] || upper(pivot) - lower(pivot) > .75 * width) continue;
      if (upper(ready) - lower(ready) < Math.max(ranges[pivot], .1 * width)) continue;

      // A small wick may pierce a rail. A prior closing break would mean
      // the shape had already ended before we could have recognized it.
      let intact = true;
      for (let i = start; i <= ready; i++) {
        const {close, high, low} = bars[i];
        if (close > upper(i) || close < lower(i) ||
            high > upper(i) + .5 * ranges[i] || low < lower(i) - .5 * ranges[i]) {
          intact = false;
          break;
        }
      }
      if (!intact) continue;

      const kind = classify(upper(pivot) - upper(start), lower(pivot) - lower(start), width);
      const expiry = pivot + Math.min(21, Math.floor(span / 2));
      for (let end = ready; end < bars.length; end++) {
        earliest = end;
        const top = upper(end), bottom = lower(end);
        // Retire before the apex, even if no close has decided the setup.
        if (bottom <= 0 || top - bottom < .1 * width) break;
        const close = bars[end].close;
        const breakSide = close > top ? "up" : close < bottom ? "down" : undefined;
        if (!breakSide && end === expiry) break;
        if (!breakSide && end < bars.length - 1) continue;

        const rising = kind === "Rising wedge";
        const failed = (rising && breakSide === "up") || (kind === "Falling wedge" && breakSide === "down");
        matches.push({
          kind, start, pivot, end, breakSide,
          status: !breakSide ? "Forming" : failed ? "Failed" : "Breakout",
          trigger: rising ? bottom : top,
          invalidation: rising ? top : bottom,
          detail: Math.round(100 * (1 - (top - bottom) / width)) + "% narrower",
          rails: [{start, end, from: upper(start), to: top}, {start, end, from: lower(start), to: bottom}],
        });
        break;
      }
      break;
    }
  }
  return matches.reverse();
}
