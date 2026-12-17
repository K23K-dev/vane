import { expect, it } from "vitest";
import { contractions } from "../features/technicals/contractions";
import { swings } from "../features/technicals/trends";
import type { Bar } from "../features/technicals/types";

// Four turns at sessions 4, 12, 20, 28 followed by three confirming bars.
function turns(a: number, b: number, c: number, d: number) {
  const prices: number[] = [];
  function leg(start: number, end: number, n: number) {
    for (let i = 0; i < n; i++) prices.push(start + (end - start) * i / n);
  }
  leg(100, a, 4);
  leg(a, b, 8);
  leg(b, c, 8);
  leg(c, d, 8);
  leg(d, (d + c) / 2, 4);
  return prices;
}

function bars(prices: number[]): Bar[] {
  return prices.map((close, i) => ({
    date: new Date(Date.UTC(2024, 0, i + 1)).toISOString().slice(0, 10),
    open: close, high: close + 1, low: close - 1, close, volume: 1000,
  }));
}

const scan = (history: Bar[]) => contractions(history, swings(history));
const mirror = (prices: number[]) => prices.map(p => 200 - p);
const rising = turns(110, 90, 114, 102);
const ascending = turns(110, 90, 110, 98);
const symmetrical = turns(110, 90, 106, 94);

it.each([
  {kind: "Rising wedge", setup: rising, upper: 117.75, lower: 103.25, up: "Failed", down: "Breakout"},
  {kind: "Falling wedge", setup: mirror(rising), upper: 96.75, lower: 82.25, up: "Breakout", down: "Failed"},
  {kind: "Ascending triangle", setup: ascending, upper: 111, lower: 98.5, up: "Breakout", down: "Breakout"},
  {kind: "Descending triangle", setup: mirror(ascending), upper: 101.5, lower: 89, up: "Breakout", down: "Breakout"},
  {kind: "Symmetrical triangle", setup: symmetrical, upper: 104.25, lower: 93.75, up: "Breakout", down: "Breakout"},
])("fits $kind through confirmed wicks and resolves both directions", ({kind, setup, upper, lower, up, down}) => {
  const history = bars(setup);
  expect(scan(history.slice(0, -1))).toEqual([]);
  const matches = scan(history);
  expect(matches).toHaveLength(1);
  const pattern = matches[0];
  expect(pattern).toMatchObject({
    kind, start: 4, pivot: 28, end: 31, status: "Forming",
    trigger: kind === "Rising wedge" ? lower : upper, invalidation: kind === "Rising wedge" ? upper : lower,
    rails: [{start: 4, end: 31, to: upper}, {start: 4, end: 31, to: lower}],
  });
  for (const point of swings(history)) {
    const rail = pattern.rails[point.side === "high" ? 0 : 1];
    expect(rail.from + (rail.to - rail.from) * (point.index - rail.start) / (rail.end - rail.start)).toBeCloseTo(point.price);
  }
  for (const [breakSide, price, status] of [["up", 130, up], ["down", 70, down]] as const) {
    const [outcome] = scan(bars([...setup, price, 200 - price]));
    expect(outcome).toMatchObject({kind, status, breakSide, end: 32});
    expect(outcome.rails.map(s => s.end)).toEqual([32, 32]);
    expect(outcome.trigger).toBe(outcome.rails[kind === "Rising wedge" ? 1 : 0].to);
  }
});

it("uses the projected levels and waits for a strict closing break, ignoring later wicks", () => {
  const inside = [...symmetrical, 104, 103.75];
  expect(scan(bars(inside))[0]).toMatchObject({status: "Forming", end: 33, trigger: 103.75});
  expect(scan(bars([...inside, 103.6]))[0]).toMatchObject({
    status: "Breakout", end: 34, trigger: 103.5, invalidation: 94.5, detail: "63% narrower",
  });
});

it("rejects parallel, expanding, barely narrowing or already breached shapes", () => {
  for (const prices of [
    [], Array(40).fill(100), turns(110, 90, 114, 94), turns(110, 90, 112, 88), turns(110, 90, 110, 91),
    [...ascending.slice(0, -1), 112, 100],
  ]) expect(scan(bars(prices))).toEqual([]);
  const history = bars(ascending);
  history[22].low = 80;
  expect(scan(history)).toEqual([]);
});

it("retires quiet setups and ignores a close after the rails converge", () => {
  expect(scan(bars([...ascending, ...Array(12).fill(106), 120]))).toEqual([]);
  const steep = turns(110, 90, 110, 104);
  expect(scan(bars(steep))[0]).toMatchObject({status: "Forming"});
  expect(scan(bars([...steep, ...Array(6).fill(110), 120]))).toEqual([]);
});

it("keeps outcomes unchanged as new sessions and pivots arrive, without overlapping setups", () => {
  const history = bars([...rising, 130, ...Array(35).fill(100), ...ascending, 80, ...Array(35).fill(100)]);
  const all = scan(history);
  expect(all.map(p => [p.kind, p.status])).toEqual([["Ascending triangle", "Breakout"], ["Rising wedge", "Failed"]]);
  expect(all[1].end).toBeLessThan(all[0].start);
  for (let n = 1; n <= history.length; n++) {
    const settled = scan(history.slice(0, n)).filter(p => p.status !== "Forming");
    expect(settled).toEqual(all.filter(p => p.end < n));
  }
});
