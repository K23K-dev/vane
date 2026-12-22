import { expect, it } from "vitest";
import { channel } from "../../features/technicals/patterns";
import { trendLines } from "../../features/technicals/trends";

function sessions(count = 37) {
  return Array.from({length: count}, (_, i) => ({
    date: new Date(Date.UTC(2026, 0, i + 1)).toISOString().slice(0, 10),
    open: 102, high: 105, low: 101, close: 103,
  }));
}

it("fits rising support and falling resistance to visible wicks with absolute pivot indexes", () => {
  const bars = sessions();
  bars[6].low = 95;
  bars[18].low = 96.3;
  bars[30].low = 97;
  bars[9].high = 111;
  bars[21].high = 109.8;
  bars[33].high = 109;
  expect(trendLines(bars, 3, 36)).toEqual([
    {side: "Support", start: 6, end: 36, from: 95, to: 97.5, anchors: [6, 18, 30]},
    {side: "Resistance", start: 9, end: 36, from: 111, to: 108.75, anchors: [9, 21, 33]},
  ]);
});

it("waits for the third confirming session and ignores everything past the visible end", () => {
  const bars = sessions();
  for (const i of [6, 18, 19, 30]) bars[i].low = 97;
  bars[34].low = 90;
  expect(trendLines(bars, 0, 32)).toEqual([]);
  const confirmed = trendLines(bars, 0, 33);
  expect(confirmed).toEqual(trendLines(bars.slice(0, 34), 0, 33));
  expect(confirmed).toEqual([
    {side: "Support", start: 6, end: 33, from: 97, to: 97, anchors: [6, 18, 30]},
  ]);
  expect(trendLines(bars, 0, 34)).toEqual([]);
});

it("rejects a material closing break between pivots even after the price recovers", () => {
  const bars = sessions();
  bars[6].high = bars[30].high = 110;
  bars[18].high = 111.5;
  bars[18].close = 111.25;
  expect(trendLines(bars, 0, 36)).toEqual([]);
});

it("does not count clusters of nearby wick lows as extra tests of support", () => {
  const bars = sessions();
  for (const i of [6, 10, 26, 30]) bars[i].low = 96;
  expect(trendLines(bars, 0, 36)).toEqual([
    {side: "Support", start: 6, end: 36, from: 96, to: 96, anchors: [6, 30]},
  ]);
});

it("prefers closer contacts when two support lines have the same number of pivots", () => {
  const bars = sessions();
  bars[6].low = bars[30].low = 97;
  bars[14].low = 95;
  bars[22].low = 96;
  expect(trendLines(bars, 0, 36)[0].anchors).toEqual([14, 22, 30]);
});

it("limits the extension of a two-turn line and never uses a pivot outside the window", () => {
  const bars = sessions(60);
  bars[6].low = 98;
  bars[30].low = 96;
  expect(trendLines(bars, 0, 36)).toEqual([
    {side: "Support", start: 6, end: 36, from: 98, to: 95.5, anchors: [6, 30]},
  ]);
  expect(trendLines(bars, 7, 36)).toEqual([]);
  expect(trendLines(bars, 0, 59)).toEqual([]);
});

it("does not invent lines from short or featureless histories", () => {
  expect(trendLines([], 0, -1)).toEqual([]);
  expect(trendLines(sessions(10), 0, 9)).toEqual([]);
  expect(trendLines(sessions(), 0, 36)).toEqual([]);
});

it("fits the narrowest bear flag to the wicks between the pivot and deciding candle", () => {
  const bars = sessions(7);
  bars[1].low = 90;
  bars[2].low = 99;
  bars[4].high = 108;
  bars[6].low = 85;
  const [top, bottom] = channel(bars, 1, 5, -1);
  expect(bottom).toEqual({start: 2, end: 5, from: 99, to: 101});
  expect(top.from).toBeCloseTo(108 - 4 / 3, 8);
  expect(top.to).toBeCloseTo(108 + 2 / 3, 8);
  expect(channel(bars.slice(0, 6), 1, 5, -1)).toEqual([top, bottom]);
});

it("uses two highs to fit a falling bull flag even with flat closes", () => {
  const bars = sessions(5);
  bars[1].high = 108;
  bars[2].high = 107;
  bars[3].low = 98;
  expect(channel(bars, 0, 4, 1)).toEqual([
    {start: 1, end: 4, from: 108, to: 105},
    {start: 1, end: 4, from: 100, to: 97},
  ]);
});

it("fits two candles and keeps the channel level when the slope would follow the pole", () => {
  const bars = sessions(3);
  bars[1].high = 107;
  bars[2].low = 99;
  expect(channel(bars, 0, 2, 1)).toEqual([
    {start: 1, end: 2, from: 107, to: 105},
    {start: 1, end: 2, from: 101, to: 99},
  ]);
  expect(channel(bars, 0, 2, -1)).toEqual([
    {start: 1, end: 2, from: 107, to: 107},
    {start: 1, end: 2, from: 99, to: 99},
  ]);
});
