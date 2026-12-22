import { expect, it } from "vitest";
import { contractions } from "../../features/technicals/contractions";
import { scanPatterns } from "../../features/technicals/patterns";
import { swingHistory } from "../../features/technicals/trends";
import type { Bar } from "../../features/technicals/types";
import { bars } from "./bars";

// Turns every eight sessions starting at index 4, then three confirming bars.
function turns(...pivots: number[]) {
  const prices: number[] = [];
  function leg(start: number, end: number, n: number) {
    for (let i = 0; i < n; i++) prices.push(start + (end - start) * i / n);
  }
  leg(100, pivots[0], 4);
  for (let i = 1; i < pivots.length; i++) leg(pivots[i - 1], pivots[i], 8);
  const last = pivots.at(-1)!;
  leg(last, (last + pivots.at(-2)!) / 2, 4);
  return prices;
}

const scan = (history: Bar[]) => contractions(swingHistory(history));
const mirror = (prices: number[]) => prices.map(p => 200 - p);
const rising = turns(110, 90, 114, 102);
const ascending = turns(110, 90, 110, 98);
const symmetrical = turns(110, 90, 106, 94);

it("measures a downward triangle break and the following close against the lower rail", () => {
  const history = bars([...ascending, 96, 101]);
  const p = scanPatterns(history).find(p => p.kind === "Ascending triangle")!;
  const atr = swingHistory(history).ranges[p.end];
  expect(p.quality?.strength).toBeCloseTo((p.invalidation - 96) / atr);
  expect(p.quality?.followUp).toEqual({label: "Failed break", index: 33});
});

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
  for (const point of swingHistory(history).points) {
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

it("counts independent rail contacts and freezes the fit before the breakout", () => {
  const prices = turns(110, 90, 110, 93, 110, 96);
  const expected = {kind: "Ascending triangle", railFit: "Clear", railTouches: [3, 3]};
  expect(scan(bars(prices))[0]).toMatchObject({...expected, status: "Forming"});
  expect(scan(bars([...prices, 120, 80]))[0]).toMatchObject({...expected, status: "Breakout"});
});

it("marks borderline slopes ambiguous and rejects excessive backwards projection on either rail", () => {
  const borderline = turns(110, 90, 112, 100);
  const steep = turns(110, 90, 115, 106); // 8 of the opening 30 points never traded.
  for (const shape of [borderline, mirror(borderline)]) {
    expect(scan(bars(shape))[0]).toMatchObject({railFit: "Ambiguous", railTouches: [2, 2]});
  }
  for (const shape of [steep, mirror(steep)]) expect(scan(bars(shape))).toEqual([]);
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
