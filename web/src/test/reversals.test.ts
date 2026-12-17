import { expect, it } from "vitest";
import { reversals } from "../features/technicals/reversals";
import { swings } from "../features/technicals/trends";
import type { Bar } from "../features/technicals/types";

function bars(closes: number[], inverse = false): Bar[] {
  return closes.map((price, i) => {
    const close = inverse ? 220 - price : price;
    return {date: new Date(Date.UTC(2024, 0, i + 1)).toISOString().slice(0, 10),
      open: close, high: close + 1, low: close - 1, close, volume: 1000};
  });
}

// Interpolate a 12-session approach and six sessions per leg.
function path(...prices: number[]) {
  return [prices[0], ...prices.slice(1).flatMap((to, i) => {
    const n = i ? 6 : 12;
    return Array.from({length: n}, (_, j) => prices[i] + (to - prices[i]) * (j + 1) / n);
  })];
}

const scan = (history: Bar[]) => reversals(history, swings(history));
const twin = path(80, 100, 90, 101);
const shoulders = path(80, 100, 90, 112, 92, 101);
const confirm = [99, 98, 96];

it.each([
  {kind: "Double top", inverse: false, from: 89, stop: 102, prices: twin},
  {kind: "Double bottom", inverse: true, from: 131, stop: 118, prices: twin},
  {kind: "Head and shoulders", inverse: false, from: 89, stop: 113, prices: shoulders},
  {kind: "Inverse head and shoulders", inverse: true, from: 131, stop: 107, prices: shoulders},
])("tracks $kind from the third confirming session to the first deciding close", ({kind, inverse, from, stop, prices}) => {
  const shape = [...prices, ...confirm];
  const history = bars(shape, inverse);
  const pivot = prices.length - 1, ready = pivot + 3;
  const turns = prices === twin ? [12, 18, 24] : [12, 18, 24, 30, 36];
  const slope = prices === twin ? 0 : (inverse ? -1 : 1) / 6;
  expect(scan(history.slice(0, -1))).toEqual([]);
  const forming = scan(history);
  expect(forming).toHaveLength(1);
  expect(forming[0]).toMatchObject({kind, start: 12, pivot, turns, end: ready, status: "Forming", invalidation: stop,
    trigger: from + slope * (ready - 18), neckline: {start: 18, end: ready, from, to: from + slope * (ready - 18)}});

  // Wicks through both levels are harmless. A close between the two anchor
  // prices and the projected neckline is sufficient for a sloped breakout.
  const outcome = bars([...shape, 96, prices === twin ? 88 : 92, 115], inverse);
  outcome[ready + 1].high = 150;
  outcome[ready + 1].low = 70;
  expect(scan(outcome.slice(0, -2))[0].status).toBe("Forming");
  const end = ready + 2, trigger = from + slope * (end - 18);
  expect(scan(outcome)[0]).toMatchObject({kind, end, status: "Breakout", trigger, neckline: {end, to: trigger}});
  expect(scan(bars([...shape, 115, 88], inverse))[0]).toMatchObject({kind, end: ready + 1, status: "Failed"});
});

it("never backdates a break during pivot confirmation or promotes an expired setup", () => {
  for (const tail of [[88, 93, 94, 87], [96, 95, 88, 87], [...confirm, ...Array(10).fill(95), 88]]) {
    const history = bars([...twin, ...tail]);
    expect(swings(history).map(p => p.index)).toContain(24);
    expect(scan(history)).toEqual([]);
  }
  expect(scan(bars([...twin, ...confirm, 89, 102, 88]))[0]).toMatchObject({status: "Breakout", end: 30});
});

it("rejects missing trends, shallow or unequal peaks, short spans and steep necklines", () => {
  for (const prices of [
    path(95, 100, 90, 101), path(80, 100, 97.3, 100), path(80, 100, 90, 106),
    [...twin.slice(0, 13), 98, 96, 94, 91, 90, 92, 94, 96, 98, 101],
    path(80, 100, 86, 112, 95, 101),
  ]) {
    const history = bars([...prices, 99, 98.5, 98]);
    expect(swings(history).length).toBeGreaterThanOrEqual(3);
    expect(scan(history)).toEqual([]);
  }
});

it("requires a distinct head and refuses to hide a major reversal inside a double top", () => {
  const weakHead = bars([...path(80, 100, 88, 103.5, 88, 102), ...confirm]);
  const extraTurn = bars([...path(80, 100, 86, 96, 85, 101), ...confirm]);
  for (const history of [weakHead, extraTurn]) expect(swings(history)).toHaveLength(5);
  expect(scan(weakHead).some(p => p.kind === "Head and shoulders")).toBe(false);
  expect(scan(extraTurn)).toEqual([]);
});

it("preserves resolved events across every prefix and avoids repeated tests of the same high", () => {
  const history = bars([...path(80, 100, 95, 90, 95, 101, 94, 100), ...confirm, 88,
    ...Array(40).fill(80), ...shoulders, ...confirm, 115]);
  const matches = scan(history);
  expect(matches.map(p => [p.kind, p.status])).toEqual([["Head and shoulders", "Failed"], ["Double top", "Breakout"]]);
  for (let end = 0; end < history.length; end++) {
    const seen = scan(history.slice(0, end + 1));
    expect(seen.filter(p => p.status !== "Forming")).toEqual(matches.filter(p => p.end <= end));
    for (const p of seen) expect(p.end).toBeGreaterThanOrEqual(p.pivot + 3);
  }
});
