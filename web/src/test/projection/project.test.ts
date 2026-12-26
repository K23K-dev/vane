import { expect, it } from "vitest";
import { firstHit, forecast, issues, MAX_YEARS, type Plan } from "../../features/projection/project";

const plan: Plan = {initial: 1000, monthly: 100, years: 2, increase: 0, inflation: 3, goal: 5000};
const example = {...plan, initial: 10000, monthly: 500, years: 20, inflation: 2.5, goal: 250000};
const mixed = [{weight: 60, rate: 12}, {weight: 40, rate: 3}];
const single = (rate: number) => [{weight: 100, rate}];

it("compounds each position independently and lets weights drift without rebalancing", () => {
  const holdings = [{weight: 50, rate: -10}, {weight: 50, rate: 12}];
  const {points} = forecast({...plan, monthly: 0}, false, holdings, "never");
  expect(points).toHaveLength(25);
  expect(points[0]).toEqual({month: 0, contributed: 1000, balance: 1000, balances: [500, 500]});
  expect(points[12].balances[0]).toBeCloseTo(450, 8);
  expect(points[12].balances[1]).toBeCloseTo(560, 8);
  expect(points[24].balances[0]).toBeCloseTo(405, 8);
  expect(points[24].balances[1]).toBeCloseTo(627.2, 8);
  expect(points[24].balance).toBeCloseTo(1032.2, 8);
});

it("buys at target weights at month-end and raises the thirteenth deposit", () => {
  const inputs = {...plan, initial: 0, increase: 10};
  const {points} = forecast(inputs, false, mixed, "never");
  expect(points[1]).toEqual({month: 1, contributed: 100, balance: 100, balances: [60, 40]});
  expect(points[12].contributed).toBe(1200);
  expect(points[13].contributed).toBeCloseTo(1310);
  expect(points[24].contributed).toBeCloseTo(2520);
  const rate = 1.12 ** (1 / 12) - 1;
  expect(points[12].balances[0]).toBeCloseTo(60 * 0.12 / rate, 8);
  expect(points[13].balances[0]).toBeCloseTo(points[12].balances[0] * (1 + rate) + 66, 8);
});

it("rebalances after the final close of a full interval measured from the projection start", () => {
  const {points} = forecast(example, false, mixed, "annually");
  const drift = forecast(example, false, mixed, "never").points;
  expect(points[11]).toEqual(drift[11]);
  expect(points[12].balance).toBeCloseTo(17066.77325389, 7);
  expect(points[12].balance).toBe(drift[12].balance);
  expect(points[12].balances[0]).toBeCloseTo(points[12].balance * 0.6, 8);
  expect(points[12].balances[1]).toBeCloseTo(points[12].balance * 0.4, 8);
  expect(points[13].balance).toBeLessThan(drift[13].balance);
});

// Independent annuity benchmarks for a 60/40 portfolio with 12% and 3% annual returns.
it.each([
  {schedule: "never", balance: 403836.41, cagr: 9.8195815113, real: 246449.63},
  {schedule: "annually", balance: 348080.77, cagr: 8.4, real: 212423.58},
  {schedule: "quarterly", balance: 345163.49, cagr: 8.3320603061, real: 210643.25},
  {schedule: "monthly", balance: 344509.30, cagr: 8.3168858507, real: 210244.01},
] as const)("projects balances and a deposit-independent CAGR with $schedule rebalancing", ({schedule, balance, cagr, real}) => {
  const nominal = forecast(example, false, mixed, schedule);
  const adjusted = forecast(example, true, mixed, schedule);
  expect(nominal.points[240].balance).toBeCloseTo(balance, 2);
  expect(nominal.points[240].contributed).toBe(130000);
  expect(adjusted.points[240].balance).toBeCloseTo(real, 2);
  expect(nominal.cagr).toBeCloseTo(cagr, 8);
  expect(adjusted.cagr).toBe(nominal.cagr);
  expect(forecast({...example, initial: 0, monthly: 0}, false, mixed, schedule).cagr).toBe(nominal.cagr);
});

it("discounts each payment at deposit and each balance at the selected month", () => {
  const inputs = {...plan, increase: 5};
  const nominal = forecast(inputs, false, mixed, "quarterly").points;
  const real = forecast(inputs, true, mixed, "quarterly").points;
  for (const i of [0, 1]) {
    expect(real[24].balances[i]).toBeCloseTo(nominal[24].balances[i] / 1.03 ** 2, 8);
  }
  const present = (1 - 1 / 1.03) / (1.03 ** (1 / 12) - 1);
  expect(real[24].contributed).toBeCloseTo(1000 + 100 * present + 105 * present / 1.03, 8);
  const matched = forecast(inputs, true, single(3), "never").points;
  expect(matched[24].balance).toBeCloseTo(real[24].contributed, 8);
  const flat = {...inputs, inflation: 0};
  expect(forecast(flat, true, mixed, "annually")).toEqual(forecast(flat, false, mixed, "annually"));
});

it("matches a single holding at equal rates and adjusts goal timing for inflation", () => {
  const same = [{weight: 25, rate: 7}, {weight: 75, rate: 7}];
  const {points} = forecast(example, false, same, "monthly");
  const real = forecast(example, true, single(7), "never").points;
  expect(points[240].balance).toBeCloseTo(292465.03, 2);
  expect(real[240].balance).toBeCloseTo(178482.91, 2);
  expect(firstHit(points, example.goal)).toBe(220);
  expect(firstHit(real, example.goal)).toBeUndefined();
  expect(firstHit(forecast(example, true, single(10), "never").points, example.goal)).toBe(235);
});

it("checks goals to the cent, including month zero and the last month", () => {
  const {points} = forecast({...plan, years: 1, monthly: 0}, false, single(7), "never");
  expect(firstHit(points, 1000)).toBe(0);
  expect(firstHit(points, 1070)).toBe(12);
  expect(firstHit(points, 1070.01)).toBeUndefined();
  expect(firstHit([], 1)).toBeUndefined();
});

it("normalizes rounded allocations within the backtest tolerance", () => {
  const accepted = [{weight: 50, rate: 0}, {weight: 49.995, rate: 0}];
  const {points, cagr} = forecast(plan, false, accepted, "never");
  expect(points[0].balances[0]).toBeCloseTo(1000 * 50 / 99.995, 8);
  expect(points[24].balance).toBeCloseTo(3400, 8);
  expect(cagr).toBe(0);
});

it("accepts inclusive boundaries without overflow", () => {
  const max = {years: MAX_YEARS, initial: 1e9, monthly: 1e9, increase: 25, inflation: 25, goal: 1e12};
  expect(issues(max)).toEqual({});
  const {points, cagr} = forecast(max, false, [{weight: 50, rate: -50}, {weight: 50, rate: 50}], "never");
  expect(points).toHaveLength(601);
  const last = points[600];
  expect([last.balance, last.contributed, ...last.balances, cagr].every(Number.isFinite)).toBe(true);
  expect(issues({years: 1, initial: 0, monthly: 0, goal: 1, increase: 0, inflation: 0})).toEqual({});
});

it("flags invalid plan fields and refuses to generate a misleading series", () => {
  const invalid = {initial: -1, monthly: 1e9 + 1, years: 1.5, increase: 26, inflation: -1, goal: 0};
  expect(Object.keys(issues(invalid)).sort()).toEqual(Object.keys(plan).sort());
  for (const field of Object.keys(plan) as (keyof Plan)[]) {
    expect(issues({...plan, [field]: NaN})[field]).toBeTruthy();
  }
  for (const years of [0, 1.5, 51, Infinity]) {
    expect(forecast({...plan, years}, false, mixed, "never").points).toEqual([]);
  }
});

it("rejects invalid allocations, rates and schedules", () => {
  const invalid = [
    [], single(NaN), single(-51), single(51), single(Infinity),
    [{weight: NaN, rate: 0}], [{weight: 100.001, rate: 7}],
    [{weight: 0, rate: 2}, {weight: 100, rate: 3}],
    [{weight: 50, rate: 3}, {weight: 49.994, rate: 7}],
    Array.from({length: 11}, () => ({weight: 100 / 11, rate: 5})),
  ];
  for (const holdings of invalid) expect(forecast(plan, false, holdings, "monthly").points).toEqual([]);
  // @ts-expect-error Simulate an invalid saved value.
  expect(forecast(plan, true, mixed, "weekly").points).toEqual([]);
});
