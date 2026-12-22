import { expect, it } from "vitest";
import { scanTimeframes } from "../../features/technicals/intervals";
import type { Bar } from "../../features/technicals/types";

function bar(date: string, close: number, volume?: number): Bar {
  return {date, open: close, high: close + 1, low: close - 1, close, volume};
}

it("respects exchange holidays and excludes partial weeks at both edges", () => {
  const prices = [
    bar("2024-03-22", 110), bar("2024-03-25", 101, 100), bar("2024-03-26", 97, 200),
    bar("2024-03-27", 105, 300), bar("2024-03-28", 102, 400),
  ];
  const scans = scanTimeframes(prices, "2024-03-21", "2024-04-01");
  expect(scans.Daily).toEqual({patterns: []});
  expect(scans.Weekly.bars).toEqual([{
    startDate: "2024-03-25", date: "2024-03-28", open: 101, high: 106, low: 96, close: 102, volume: 250,
  }]);
  expect(scanTimeframes(prices.slice(0, -1), "2024-03-21", "2024-03-28").Weekly.bars).toEqual([]);
  expect(scanTimeframes(prices).Weekly.bars).toEqual([]);
});

it("keeps early closes in OHLC, ignores short-day volume and preserves unknown volume", () => {
  const prices = [bar("2024-11-25", 100, 150), bar("2024-11-26", 99, 100), bar("2024-11-27", 101, 200),
    {...bar("2024-11-29", 104, 20), short_session: true}];
  const week = () => scanTimeframes(prices, "2024-11-22", "2024-12-02").Weekly.bars[0];
  expect(week()).toMatchObject({close: 104, high: 105, volume: 150});
  prices[0].volume = null;
  expect(week().volume).toBeUndefined();
});

it("only confirms a weekly breakout when the final trading session has closed", () => {
  const closes = [100,104,108,112,116,120,118,117,115,116];
  const prices = closes.map((close, i) => bar(new Date(Date.UTC(2024, 8, 20 + i * 7)).toISOString().slice(0, 10), close, 100));
  const patterns = (next: string) => scanTimeframes(prices, "2024-09-13", next).Weekly.patterns;
  prices.push(bar("2024-11-27", 125, 100));
  expect(patterns("2024-11-29")).toContainEqual(expect.objectContaining({kind: "Bull flag", status: "Forming"}));
  prices.push(bar("2024-11-29", 125, 100));
  expect(patterns("2024-12-02")).toContainEqual(expect.objectContaining({kind: "Bull flag", status: "Breakout"}));
});
