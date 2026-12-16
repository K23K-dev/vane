import { expect, it } from "vitest";
import { halvingCycle, simpleMovingAverage } from "../../charts/bitcoinSeries";

const prices = (values: number[]) => values.map((value, i) => ({
  date: new Date(Date.UTC(2024, 1, 28 + i)).toISOString().slice(0, 10), value, open: 99,
}));

it("averages trailing daily closes including leap day, without looking ahead", () => {
  const points = prices([3, 6, 12, 18, 900]);
  const averages = simpleMovingAverage(points, 3);
  expect(averages).toEqual([null, null, 7, 12, 310]);
  expect(averages.slice(0, -1)).toEqual(simpleMovingAverage(points.slice(0, -1), 3));
});

it("requires a fresh full window after a missing UTC day", () => {
  const points = prices([2, 4, 6, 8, 10]).filter((_, i) => i !== 2);
  expect(simpleMovingAverage(points, 2)).toEqual([null, 3, null, 9]);
});

it.each([0, -1, NaN, Infinity])("resets the moving average on a close of %s", invalid => {
  expect(simpleMovingAverage(prices([2, 4, invalid, 8, 10]), 2)).toEqual([null, 3, null, null, 9]);
});

it("starts each cycle on its actual UTC halving date", () => {
  expect(halvingCycle("2012-11-27")).toBeNull();
  for (const start of ["2012-11-28", "2016-07-09", "2020-05-11", "2024-04-20"]) {
    expect(halvingCycle(start)).toEqual({ start, year: 1, days: 0 });
  }
  expect(halvingCycle("2024-04-19")).toEqual({ start: "2020-05-11", year: 4, days: 1439 });
});

it("advances cycle years on calendar anniversaries across leap years", () => {
  expect(halvingCycle("2019-07-08")).toEqual({ start: "2016-07-09", year: 3, days: 1094 });
  expect(halvingCycle("2019-07-09")).toEqual({ start: "2016-07-09", year: 4, days: 1095 });
  expect(halvingCycle("2020-05-10")).toEqual({ start: "2016-07-09", year: 4, days: 1401 });
});
