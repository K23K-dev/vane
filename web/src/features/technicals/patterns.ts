import type { Bar, Pattern, Segment } from "./types";
import { contractions } from "./contractions";
import { assessPattern } from "./quality";
import { reversals } from "./reversals";
import { swingHistory, type SwingHistory } from "./trends";

const percent = (ratio: number) => Math.round(ratio * 100) + "%";

export const developing = (p: Pattern) => p.status === "Early" || p.status === "Forming";

export function outcome(p: Pattern) {
  if ("breakSide" in p && p.breakSide && p.status === "Breakout") {
    return p.breakSide === "up" ? "Breakout ↑" : "Breakout ↓";
  }
  return p.status;
}

// Freeze the trigger and invalidation level once a setup qualifies. Only a
// subsequent close can settle it. An uneventful timeout isn't a failure.
function resolve(bars: Bar[], ready: number, expiry: number, trigger: number, stop: number):
  { end: number; status?: Pattern["status"] } {
  // An early candidate can disappear. It never counts as a historical outcome.
  if (ready >= bars.length) return {end: bars.length - 1, status: "Early"};
  const direction = Math.sign(trigger - stop);
  const end = Math.min(expiry, bars.length - 1);
  for (let i = ready + 1; i <= end; i++) {
    if ((bars[i].close - trigger) * direction > 0) return {end: i, status: "Breakout"};
    if ((bars[i].close - stop) * direction < 0) return {end: i, status: "Failed"};
  }
  return {end, status: end < expiry ? "Forming" : undefined};
}

// Parallel lines enclose the flag candles. Leave the deciding candle outside
// this fit so a breakout doesn't drag the channel along with it.
export function channel(bars: Bar[], pivot: number, end: number, direction: number): [Segment, Segment] {
  const start = pivot + 1;
  function fit(slope: number) {
    let top = -Infinity, bottom = Infinity;
    for (let i = start; i <= end; i++) {
      const offset = slope * (i - start);
      top = Math.max(top, bars[i].high - offset);
      bottom = Math.min(bottom, bars[i].low - offset);
    }
    return {slope, top, bottom, width: top - bottom};
  }

  // Width varies linearly between slopes where two highs or two lows
  // touch the same edge. Check those slopes and the horizontal limit.
  let best = fit(0);
  for (let i = start; i < end; i++) {
    for (let j = i + 1; j <= end; j++) {
      for (const edge of ["high", "low"] as const) {
        const slope = (bars[j][edge] - bars[i][edge]) / (j - i);
        if (slope * direction >= 0) continue;
        const next = fit(slope);
        const gain = best.width - next.width;
        if (gain > 1e-8 || (Math.abs(gain) <= 1e-8 && Math.abs(slope) < Math.abs(best.slope))) best = next;
      }
    }
  }
  const line = (from: number) => ({start, end, from, to: from + best.slope * (end - start)});
  return [line(best.top), line(best.bottom)];
}

export function flagPole(bars: Bar[], pivot = bars.length - 1, earliest = 0) {
  if (pivot < 4) return;
  const peak = bars[pivot].close;
  const direction = Math.sign(peak - bars[pivot - 1].close);
  if (!direction) return;

  // 4–15 session pole, at least 7%, with most movement in one direction.
  let start = pivot;
  for (let i = pivot - 1; i >= Math.max(earliest, pivot - 15); i--) {
    if ((peak - bars[i].close) * direction <= 0) break;
    if ((bars[start].close - bars[i].close) * direction > 0) start = i;
  }
  const base = bars[start].close;
  const pole = (peak - base) * direction;
  if (pivot - start < 4 || pole < base * .07) return;
  // Don't carve a pole out of the middle of a much longer advance or decline.
  for (let i = start - 1; i >= Math.max(0, start - 3); i--) {
    if ((base - bars[i].close) * direction > 0) return;
  }
  let travel = 0;
  for (let i = start + 1; i <= pivot; i++) {
    const step = Math.abs(bars[i].close - bars[i - 1].close);
    if (step > pole * .65) return;
    travel += step;
  }
  if (pole < travel * .6) return;
  return {start, peak, direction, pole, base};
}

function flag(bars: Bar[], pivot: number, earliest: number, matches: Pattern[]) {
  const move = flagPole(bars, pivot, earliest);
  if (!move) return earliest;
  const {start, peak, direction, pole, base} = move;

  // Four sideways or countertrend closes, pulling back 8–40% of the pole.
  // Check the full candle range too, so turbulent sessions don't pass as tight.
  const ready = pivot + 4;
  const observed = Math.min(ready, bars.length - 1);
  let retracement = 0, high = bars[pivot].high, low = bars[pivot].low;
  for (let i = pivot + 1; i <= observed; i++) {
    const drop = (peak - bars[i].close) * direction;
    if (drop < 0 || drop > pole * .4) return earliest;
    retracement = Math.max(retracement, drop);
    high = Math.max(high, bars[i].high);
    low = Math.min(low, bars[i].low);
  }
  if (retracement < pole * .08 || high - low > pole * .65) return earliest;
  if ((bars[observed].close - bars[pivot + 1].close) * direction > pole * .05) return earliest;

  const trigger = direction > 0 ? bars[pivot].high : bars[pivot].low;
  const invalidation = peak - direction * pole * .4;
  const {end, status} = resolve(bars, ready, pivot + 15, trigger, invalidation);
  // The flag must stay tight until the deciding candle. Retire it on the
  // first excessive swing, even if a later close crosses the original pole.
  const last = status === "Breakout" || status === "Failed" ? end - 1 : end;
  for (let i = ready + 1; i <= last; i++) {
    high = Math.max(high, bars[i].high);
    low = Math.min(low, bars[i].low);
    if (high - low > pole * .65) return i;
  }
  if (status) {
    const rails = channel(bars, pivot, last, direction);
    matches.push({kind: direction > 0 ? "Bull flag" : "Bear flag", start, pivot, end, status, trigger, invalidation, rails,
      detail: status === "Early" ? (end - pivot) + " of 4 consolidation days" : `${percent(pole / base)} pole · ${pivot - start} sessions`});
  }
  return end;
}

function priorAdvance(bars: Bar[], left: number) {
  let base = Infinity;
  for (let i = left - 1; i >= Math.max(0, left - 50); i--) {
    if (i > left - 10 && bars[i].close > bars[left].close) return false;
    if (i <= left - 10) base = Math.min(base, bars[i].close);
  }
  return bars[left].close >= base * 1.1;
}

// Compare each side to a parabola through its rim and the low. A V spends
// too little time in the bottom quarter, even when the rims line up.
function cupError(bars: Bar[], left: number, low: number, right: number) {
  const floor = bars[low].close;
  let squared = 0, nearBottom = 0;
  for (let i = left + 1; i < right; i++) {
    const rim = i < low ? left : right;
    const height = (bars[i].close - floor) / (bars[rim].close - floor);
    if (height > 1) return Infinity;
    if (height <= .25) nearBottom++;
    const expected = ((i - low) / (rim - low)) ** 2;
    squared += (height - expected) ** 2;
  }
  return nearBottom * 3 < right - left ? Infinity : squared / (right - left);
}

function cup(bars: Bar[], right: number, earliest: number, matches: Pattern[]) {
  const rim = bars[right].close;
  const ready = right + 5;
  let handle = right;
  for (let i = right + 1; i <= Math.min(ready, bars.length - 1); i++) {
    if (bars[i].close > rim) return earliest;
    if (bars[i].close < bars[handle].close) handle = i;
  }
  const dip = rim - bars[handle].close;
  if (dip < rim * .01 || dip > rim * .12) return earliest;

  // Pick the closest rounded fit known on the fifth handle session. Search
  // backwards, maintaining the low as the candidate cup widens.
  let best = .22 ** 2;
  let start = -1, low = right, bottom = right;
  for (let left = right - 1; left >= Math.max(earliest, right - 160); left--) {
    const price = bars[left].close;
    if (price < bars[low].close) low = left;
    const width = right - left;
    if (width < 30 || Math.abs(rim - price) > price * .04) continue;
    if (low - left < width / 4 || right - low < width / 4) continue;
    const depth = price - bars[low].close;
    if (depth < price * .08 || depth > price * .4 || dip > depth * .45) continue;
    if (!priorAdvance(bars, left)) continue;
    const error = cupError(bars, left, low, right);
    if (error < best) {
      best = error;
      start = left;
      bottom = low;
    }
  }
  if (start < 0) return earliest;

  const depth = bars[start].close - bars[bottom].close;
  const trigger = bars[right].high;
  const invalidation = rim - Math.min(rim * .12, depth * .45);
  const {end, status} = resolve(bars, ready, right + 25, trigger, invalidation);
  if (status) {
    const last = status === "Breakout" || status === "Failed" ? end - 1 : end;
    for (let i = ready + 1; i <= last; i++) {
      if (bars[i].close < bars[handle].close) handle = i;
    }
    matches.push({kind: "Cup and handle", start, pivot: right, end, status, trigger, invalidation,
      detail: status === "Early" ? (end - right) + " of 5 handle days"
        : `${percent(depth / bars[start].close)} cup · ${percent(1 - bars[handle].close / rim)} handle`});
  }
  return end;
}

export function detectPatterns(history: SwingHistory): Pattern[] {
  const {bars} = history;
  const matches: Pattern[] = [...reversals(history), ...contractions(history)];
  // First qualifying setup owns its interval, including when it times out.
  // A later, cleaner fit can never replace an already published outcome.
  let nextFlag = 0, nextCup = 0;
  for (let pivot = 4; pivot + 2 < bars.length; pivot++) {
    if (pivot >= nextFlag + 4) nextFlag = flag(bars, pivot, nextFlag, matches);
    if (pivot >= nextCup + 30) nextCup = cup(bars, pivot, nextCup, matches);
  }
  return matches.sort((a, b) => b.end - a.end || b.start - a.start);
}

export function scanPatterns(bars: Bar[], visibleBars = bars.length): Pattern[] {
  const history = swingHistory(bars);
  const patterns = detectPatterns(history).filter(p => p.start >= bars.length - visibleBars);
  for (const p of patterns) p.quality = assessPattern(bars, p, history.ranges[p.end]);
  return patterns;
}
