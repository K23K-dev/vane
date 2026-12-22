import type { SwingHistory } from "./trends";
import type { Contraction, Swing } from "./types";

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

// Assess the fit once, when the last turn becomes observable. Count only
// alternating confirmed contacts. A run along one edge is a single test.
function fit({bars, points, ranges}: SwingHistory, first: number, last: number) {
  const start = points[first].index, pivot = points[last].index, ready = pivot + 3;
  const range = ranges[pivot];
  const lines = boundaries(points, first, last, range);
  if (!lines) return;
  const {upper, lower} = lines;
  const width = upper(start) - lower(start);
  if (lower(start) <= 0 || width < 3 * range || upper(pivot) - lower(pivot) > .75 * width) return;
  if (upper(ready) - lower(ready) < Math.max(range, .1 * width)) return;

  let highest = -Infinity, lowest = Infinity;
  for (let i = start; i <= ready; i++) {
    const {close, high, low} = bars[i];
    if (close > upper(i) || close < lower(i) ||
        high > upper(i) + .5 * ranges[i] || low < lower(i) - .5 * ranges[i]) return;
    highest = Math.max(highest, high);
    lowest = Math.min(lowest, low);
  }
  // Projecting a steep rail back to the first turn can invent most of
  // the opening width. Require at least 75% to lie inside traded prices.
  const outside = Math.max(0, upper(start) - highest, lowest - lower(start));
  if (outside > .25 * width) return;

  const railTouches: [number, number] = [0, 0];
  let previous: Swing | undefined;
  for (let i = first; i <= last; i++) {
    const p = points[i];
    if (previous && (p.side === previous.side || p.index - previous.index < 3)) continue;
    const high = p.side === "high";
    const edge = high ? upper(p.index) : lower(p.index);
    if (Math.abs(p.price - edge) > .3 * ranges[p.index]) continue;
    railTouches[high ? 0 : 1]++;
    previous = p;
  }
  if (Math.min(...railTouches) < 2) return;

  const topMove = upper(pivot) - upper(start), bottomMove = lower(pivot) - lower(start);
  const kind = classify(topMove, bottomMove, width);
  // If moving a contact within its wick tolerance changes whether an edge
  // is flat, don't claim that the precise triangle or wedge subtype is clear.
  const borderline = (move: number) => Math.abs(Math.abs(move) - .1 * width) <= .3 * range;
  const ambiguous = borderline(topMove) || borderline(bottomMove) || outside > .2 * width;
  const railFit: Contraction["railFit"] = ambiguous ? "Ambiguous" : "Clear";
  return {start, upper, lower, width, kind, railFit, railTouches, contacts: railTouches[0] + railTouches[1]};
}

export function contractions(history: SwingHistory): Contraction[] {
  const {bars, points, ranges} = history;
  const matches: Contraction[] = [];
  // Compare only setups knowable on the same day. Prefer clear fits, then
  // more independent contacts, retaining the widest span on ties.
  let first = 0, earliest = 0;
  for (let d = 3; d < points.length; d++) {
    const pivot = points[d].index, ready = pivot + 3;
    if (ready >= bars.length) break;
    if (pivot - earliest < 15 || !(ranges[pivot] > 0)) continue;
    while (points[first].index < Math.max(earliest, pivot - 126)) first++;
    let best: ReturnType<typeof fit>;
    for (let a = first; a <= d - 3; a++) {
      if (pivot - points[a].index < 15) break;
      if (points[a].side === points[d].side) continue;
      const candidate = fit(history, a, d);
      if (!candidate) continue;
      if (!best || (candidate.railFit === "Clear" && best.railFit === "Ambiguous")
          || (candidate.railFit === best.railFit && candidate.contacts > best.contacts)) best = candidate;
    }
    if (!best) continue;
    const {start, upper, lower, width, kind, railTouches, railFit} = best;
    const expiry = pivot + Math.min(21, Math.floor((pivot - start) / 2));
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
        kind, start, pivot, end, breakSide, railFit, railTouches,
        status: !breakSide ? "Forming" : failed ? "Failed" : "Breakout",
        trigger: rising ? bottom : top,
        invalidation: rising ? top : bottom,
        detail: Math.round(100 * (1 - (top - bottom) / width)) + "% narrower",
        rails: [{start, end, from: upper(start), to: top}, {start, end, from: lower(start), to: bottom}],
      });
      break;
    }
  }
  return matches.reverse();
}
