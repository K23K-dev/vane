import { expect, it } from "vitest";
import { issues, project, type Plan } from "../../features/projection/project";

const plan: Plan = {
  initial: 1000, monthly: 100, years: 2, increase: 0, inflation: 3,
  low: -10, base: 0, high: 12, goal: 5000,
};

it("compounds each annual return over twelve months including down years", () => {
  const points = project({...plan, monthly: 0}, false);
  expect(points).toHaveLength(25);
  expect(points[0]).toEqual({month: 0, contributed: 1000, low: 1000, base: 1000, high: 1000});
  expect(points[12].low).toBeCloseTo(900, 8);
  expect(points[12].high).toBeCloseTo(1120, 8);
  expect(points[24].low).toBeCloseTo(810, 8);
  expect(points[24].base).toBe(1000);
  expect(points[24].high).toBeCloseTo(1254.4, 8);
});

it("adds the first deposit at month-end and raises the thirteenth", () => {
  const points = project({...plan, initial: 0, increase: 10}, false);
  expect(points[1]).toEqual({month: 1, contributed: 100, low: 100, base: 100, high: 100});
  expect(points[12].contributed).toBe(1200);
  expect(points[13].contributed).toBeCloseTo(1310);
  expect(points[24].base).toBeCloseTo(2520);
  const rate = 1.12 ** (1 / 12) - 1;
  expect(points[12].high).toBeCloseTo(100 * 0.12 / rate, 8);
});

it("discounts each individual payment and the entire balance to today's dollars", () => {
  const inputs = {...plan, base: plan.inflation, increase: 5};
  const nominal = project(inputs, false);
  const real = project(inputs, true);
  for (const field of ["low", "base", "high"] as const) {
    expect(real[24][field]).toBeCloseTo(nominal[24][field] / 1.03 ** 2, 8);
  }
  const present = (1 - 1 / 1.03) / (1.03 ** (1 / 12) - 1);
  expect(real[24].contributed).toBeCloseTo(1000 + 100 * present + 105 * present / 1.03, 8);
  expect(real[24].base).toBe(real[24].contributed);
  const flat = {...inputs, inflation: 0};
  expect(project(flat, true)).toEqual(project(flat, false));
});

it("accepts equal returns and inclusive boundaries without overflow", () => {
  const max = {...plan, years: 50, initial: 1e9, monthly: 1e9, increase: 25, inflation: 25,
    goal: 1e12, low: -50, base: 50, high: 50};
  expect(issues(max)).toEqual({});
  const points = project(max, false);
  expect(points).toHaveLength(601);
  expect(Object.values(points[600]).every(Number.isFinite)).toBe(true);
  expect(points[600].base).toBe(points[600].high);
  expect(project({...plan, years: 51}, false)).toEqual([]);
  expect(issues({...plan, years: 1, initial: 0, monthly: 0, goal: 1, low: 0, high: 0})).toEqual({});
});

it("flags invalid fields and refuses to generate a misleading series", () => {
  const invalid = {...plan, initial: -1, monthly: 1e9 + 1, years: 1.5, increase: 26,
    inflation: -1, low: -51, base: NaN, high: 51, goal: 0};
  expect(Object.keys(issues(invalid)).sort()).toEqual(Object.keys(plan).sort());
  expect(Object.keys(issues({...plan, low: 1, high: -1})).sort()).toEqual(["high", "low"]);
  for (const field of Object.keys(plan) as (keyof Plan)[]) {
    expect(issues({...plan, [field]: NaN})[field]).toBeTruthy();
  }
  expect(project({...plan, years: Infinity}, false)).toEqual([]);
});
