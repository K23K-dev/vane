import { expect, it } from "vitest";
import { putCallAverages } from "../../charts/putCall";
import { level } from "../../lib/market";

it.each(["weekly", "monthly"] as const)("keeps exact %s ties until the displayed ratio is rounded", interval => {
  const [average] = putCallAverages([
    {date: "2025-01-21", value: .72},
    {date: "2025-01-22", value: .76},
    {date: "2025-01-23", value: .78},
    {date: "2025-01-24", value: .76},
  ], interval);
  expect(average.value).toBe(.755);
  expect(level(average.value, "ratio")).toBe("0.76");
});

it("groups put/call readings by Monday-start week even across New Year", () => {
  const daily = [
    {date: "2024-12-27", value: .85},
    {date: "2024-12-30", value: .76},
    {date: "2024-12-31", value: .89},
    {date: "2025-01-02", value: .72},
    {date: "2025-01-06", value: .64},
  ];
  const original = daily.map(point => ({...point}));
  const weekly = putCallAverages(daily, "weekly");
  expect(weekly.map(point => point.date)).toEqual(["2024-12-27", "2025-01-02", "2025-01-06"]);
  expect(weekly[0].value).toBeCloseTo(.85);
  expect(weekly[1].value).toBeCloseTo(.79, 8);
  expect(weekly[2].value).toBeCloseTo(.64);
  expect(daily).toEqual(original);
});

it("averages only reported days in each month and skips empty months", () => {
  const monthly = putCallAverages([
    {date: "2024-12-31", value: .91},
    {date: "2025-01-02", value: .78},
    {date: "2025-01-03", value: .82},
    {date: "2025-01-30", value: 1.01},
    {date: "2025-03-05", value: .69},
  ], "monthly");
  expect(monthly.map(point => point.date)).toEqual(["2024-12-31", "2025-01-30", "2025-03-05"]);
  expect(monthly[0].value).toBeCloseTo(.91);
  expect(monthly[1].value).toBeCloseTo(.87, 8);
  expect(monthly[2].value).toBeCloseTo(.69);
  expect(putCallAverages([], "monthly")).toEqual([]);
});
