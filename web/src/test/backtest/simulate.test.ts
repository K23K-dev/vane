import { expect, it } from "vitest";
import { backtest, sharpeRatios, validateConfig, type Config, type Price } from "../../features/backtest/simulate";

const single = {name: "Stock", holdings: [{symbol: "AAA", weight: 100}]};
const mix = {name: "Mix", holdings: [{symbol: "AAA", weight: 50}, {symbol: "BBB", weight: 50}]};
const config: Config = {
  start: "2024-01-31", end: "2024-02-02", portfolios: [single, mix, {name: "Second stock", holdings: [{symbol: "BBB", weight: 100}]}],
  initial: 100, monthly: 0, rebalance: "never",
};
const days = ["2024-01-31", "2024-02-01", "2024-02-02"];
const prices = (values: number[], dates = days): Price[] => values.map((value, i) => ({value, date: dates[i]}));
const quotes = { AAA: prices([10, 20, 30]), BBB: prices([7, 7, 7]) };

it("compares only the requested portfolios in order without mutating histories", () => {
  const copy = structuredClone(quotes);
  const result = backtest(config, quotes);
  expect(result.series.map(s => s.name)).toEqual(["Stock", "Mix", "Second stock"]);
  expect(result.series.map(s => s.balances)).toEqual([[100, 200, 300], [100, 150, 200], [100, 100, 100]]);
  expect(result.series[1].totalReturn).toBeCloseTo(100);
  expect(result.series[2].recoveryDays).toBe(0);
  expect(result.series[1].cagr).toBeNull();
  expect(result.dates).toEqual(days);
  expect(result.warnings).toEqual([]);
  expect(quotes).toEqual(copy);
});

it("uses a single portfolio's full history even when another symbol has fewer dates", () => {
  const result = backtest({...config, portfolios: [single]}, {...quotes, BBB: quotes.BBB.slice(1)});
  expect(result.series).toHaveLength(1);
  expect(result.dates).toEqual(days);
  expect(result.series[0].balances).toEqual([100, 200, 300]);
  expect(result.warnings).toEqual([]);
});

it("invests each monthly deposit only after that close and lets existing holdings drift", () => {
  const result = backtest({...config, monthly: 100}, quotes);
  expect(result.invested).toBe(200);
  expect(result.series[0].balances).toEqual([100, 300, 450]);
  expect(result.series[1].balances).toEqual([100, 250, 325]);
  expect(result.series[1].totalReturn).toBeCloseTo(95); // 1.50 × 1.30
  expect(result.series[1].annual[0].value).toBeCloseTo(95);
  expect(result.series[2].balances).toEqual([100, 200, 200]);
  expect(result.series[2].totalReturn).toBe(0);
  const reset = backtest({...config, monthly: 100, rebalance: "monthly"}, quotes);
  expect(reset.series[1].balances).toEqual([100, 250, 312.5]);
});

it("does not count deposits as recovery or investment gains", () => {
  const result = backtest({...config, monthly: 1000}, {
    AAA: prices([100, 50, 75]), BBB: prices([100, 110, 99]),
  });
  const [stock, , second] = result.series;
  expect(stock.balances).toEqual([100, 1050, 1575]);
  expect(stock.maxDrawdown).toBe(-50);
  expect(stock.totalReturn).toBe(-25);
  expect(stock.recoveryDays).toBeNull();
  expect(second.recoveryDays).toBeNull();
  expect(second.dailyReturns[0]).toBeCloseTo(.1);
  expect(second.dailyReturns[1]).toBeCloseTo(-.1);
  expect(second.maxDrawdown).toBeCloseTo(-10);
  expect(second.totalReturn).toBeCloseTo(-1);
});

it.each([
  {dates: days, rebalance: "monthly", expected: 187.5},
  {dates: days, rebalance: "quarterly", expected: 200},
  {dates: ["2024-03-28", "2024-04-01", "2024-04-02"], rebalance: "quarterly", expected: 187.5},
  {dates: ["2024-03-28", "2024-04-01", "2024-04-02"], rebalance: "annually", expected: 200},
  {dates: ["2023-12-29", "2024-01-02", "2024-01-03"], rebalance: "annually", expected: 187.5},
  {dates: ["2023-12-29", "2024-01-02", "2024-01-03"], rebalance: "never", expected: 200},
] as const)("applies $rebalance rebalancing at the first new period close ($dates)", ({dates, rebalance, expected}) => {
  const result = backtest({...config, start: dates[0], end: dates[2], rebalance}, {
    AAA: prices([10, 20, 30], [...dates]), BBB: prices([7, 7, 7], [...dates]),
  });
  expect(result.series[1].balances.at(-1)).toBe(expected);
});

it("sets a common window inclusively and reports each constraint and missing session", () => {
  const result = backtest({...config, start: "2023-12-01", end: "2024-03-20"}, {
    AAA: prices([5, 10, 80, 30], ["2024-01-02", ...days]),
    BBB: prices([7, 7, 14], [days[0], days[2], "2024-03-19"]),
  });
  expect(result.dates).toEqual([days[0], days[2]]);
  expect(result.series[0].totalReturn).toBeCloseTo(200);
  expect(sharpeRatios(result, prices([0,0,0]))[0]).toBeNull();
  expect(result.series[0].maxDrawdown).toBe(0);
  expect(result.warnings).toEqual([
    expect.stringMatching(/starts.*2024-01-31.*BBB/),
    expect.stringMatching(/ends.*2024-02-02.*AAA/),
    expect.stringMatching(/1 session/),
  ]);
});

it("distinguishes coverage boundaries from missing sessions right at the edges", () => {
  const result = backtest({...config, start: "2024-01-01", end: "2024-03-31"}, {
    AAA: prices([10, 20, 30, 40], ["2024-01-08", "2024-01-10", "2024-01-11", "2024-01-15"]),
    BBB: prices([10, 20, 30, 40], ["2024-01-09", "2024-01-10", "2024-01-11", "2024-01-12"]),
  });
  expect(result.dates).toEqual(["2024-01-10", "2024-01-11"]);
  expect(result.warnings).toEqual([
    expect.stringMatching(/starts.*2024-01-10.*BBB/),
    expect.stringMatching(/ends.*2024-01-11.*BBB/),
    expect.stringMatching(/2 sessions/),
  ]);
});

it("allows Max and routine weekends and limits purchases to actual shared months", () => {
  const dates = ["2024-03-28", "2024-04-01", "2024-06-28"];
  const flat = prices([1, 1, 1], dates);
  const result = backtest({...config, start: "1900-01-01", end: "2024-06-30", monthly: 15}, {AAA: flat, BBB: flat});
  expect(result.invested).toBe(130);
  expect(result.series[0].balances).toEqual([100, 115, 130]);
  expect(result.warnings).toEqual([expect.stringMatching(/no deposit/), expect.stringMatching(/daily prices/)]);
});

it("assigns Jan returns to the new calendar year and flags partial periods", () => {
  const path: Price[] = [];
  for (let time = Date.parse("2022-01-03"); time <= Date.parse("2024-01-02"); time += 86_400_000) {
    const day = new Date(time);
    const date = day.toISOString().slice(0, 10);
    if ([0, 6].includes(day.getUTCDay()) || date === "2023-01-02" || date === "2024-01-01") continue;
    const value = date < "2022-12-30" ? 100 : date === "2022-12-30" ? 110 : date < "2024-01-02" ? 99 : 123.75;
    path.push({date, value});
  }
  const result = backtest({...config, start: "2022-01-01", end: "2024-01-02"}, {AAA: path, BBB: path});
  const annual = result.series[0].annual;
  expect(annual.map(a => [a.year, a.partial])).toEqual([[2022, false], [2023, false], [2024, true]]);
  expect(annual[0].value).toBeCloseTo(10);
  expect(annual[1].value).toBeCloseTo(-10);
  expect(annual[2].value).toBeCloseTo(25);
  const late = backtest({...config, start: "2022-12-30", end: "2023-12-31"}, {AAA: path, BBB: path});
  expect(late.series[0].annual.map(a => a.year)).toEqual([2023]);
  expect(late.series[0].annual[0].value).toBeCloseTo(-10);
});

it("keeps endpoint returns but flags a year with just two shared prices", () => {
  const path = prices([100, 110], ["2024-01-04", "2024-12-31"]);
  const result = backtest({...config, start: "2024-01-01", end: "2024-12-31"}, {AAA: path, BBB: path});
  expect(result.series[0].annual[0].value).toBeCloseTo(10);
  expect(result.series[0].annual[0].partial).toBe(true);
  expect(result.warnings).toContainEqual(expect.stringMatching(/daily prices/));
});

it("withholds daily Sharpe on weekly data for invested and cash portfolios", () => {
  const dates = Array.from({length: 53}, (_, i) =>
    new Date(Date.parse("2024-01-05") + i * 7 * 86_400_000).toISOString().slice(0, 10));
  const path = prices(dates.map((_, i) => 100 + (i % 2)), dates);
  const rates = prices(dates.map(() => 0), dates);
  for (const reservePct of [0, 10]) {
    const portfolio = {...single, entry: {mode: "lump" as const, reservePct, months: 2, tiers: []}};
    const result = backtest({...config, portfolios: [portfolio], start: dates[0], end: dates.at(-1)!}, {AAA: path}, rates);
    expect(result.warnings).toContainEqual(expect.stringMatching(/daily prices/));
    expect(sharpeRatios(result, rates)).toEqual([null]);
    if (reservePct) expect(result.sharpe).toEqual([null]);
  }
});

it.each([
  ["2024-02-28", "2025-02-27", null],
  ["2024-02-28", "2025-02-28", 21],
  ["2024-02-29", "2025-02-28", 21],
  ["2023-02-28", "2025-02-28", 10],
] as const)("annualizes by calendar anniversaries between %s and %s", (start, end, expected) => {
  const path = prices([100, 121], [start, end]);
  const result = backtest({...config, start, end, monthly: 200}, {AAA: path, BBB: path});
  const cagr = result.series[0].cagr;
  if (expected == null) expect(cagr).toBeNull();
  else expect(cagr).toBeCloseTo(expected);
  expect(result.series[0].annual[0].partial).toBe(true);
});

it("normalizes small rounding residuals without creating cash", () => {
  const p = {name: "Rounded", holdings: [{symbol: "AAA", weight: 50}, {symbol: "BBB", weight: 49.996}]};
  const path = prices([1, 2, 3]);
  const result = backtest({...config, portfolios: [p]}, {AAA: path, BBB: path});
  expect(result.series[0].balances.at(-1)).toBeCloseTo(300);
});

it.each([
  {initial: 0}, {initial: Infinity}, {initial: 1e9 + 1}, {monthly: -1}, {monthly: NaN},
  {start: "2025-02-29"}, {start: "2024-01-32"}, {end: "2024-01-31"}, {start: "04/06/2022"},
  {portfolios: [{...single, holdings: [{symbol: "", weight: 100}]}]},
  {portfolios: [{...single, holdings: [{symbol: "BAD/TRAVERSAL", weight: 100}]}]}, {portfolios: []},
  {portfolios: [single, {...mix, name: " stock "}]}, {portfolios: [{...mix, name: " "}]},
  {portfolios: [{...mix, name: "x".repeat(31)}]}, {portfolios: [...config.portfolios, {...single, name: "Fourth"}]},
  {portfolios: [{...mix, holdings: []}]},
  {portfolios: [{...mix, holdings: Array.from("ABCDEFGHIJK", symbol => ({symbol, weight: 100 / 11}))}]},
  {portfolios: [{...mix, holdings: [{symbol: "ABC", weight: 99.99}]}]},
  {portfolios: [{...mix, holdings: [{symbol: "ABC", weight: 0}, {symbol: "DEF", weight: 100}]}]},
  {portfolios: [{...mix, holdings: [{symbol: "ABC", weight: NaN}]}]},
  {portfolios: [{...mix, holdings: [{symbol: "ABC", weight: 50}, {symbol: "ABC", weight: 50}]}]},
  {portfolios: [{...mix, holdings: [{symbol: "abc", weight: 100}]}]},
])("rejects invalid configuration %#", (bad) => {
  expect(() => validateConfig({...config, ...bad})).toThrow();
});

it("rejects unavailable, invalid, unordered and nonoverlapping history", () => {
  for (const AAA of [[], prices([10, 0, 2]), prices([10, Infinity, 2]), prices([1, 2], [days[0], days[0]]),
    prices([1, 2], [days[2], days[0]]), prices([1])]) {
    expect(() => backtest(config, {...quotes, AAA})).toThrow();
  }
  expect(() => backtest(config, {AAA: quotes.AAA})).toThrow(/BBB/);
});

it("counts calendar days from the deepest trough to the first prior high, even with later dips", () => {
  const dates = ["2024-01-30","2024-01-31","2024-02-01","2024-02-02","2024-02-05","2024-02-06","2024-02-07"];
  const run = (values: number[]) => backtest({
    ...config, start:dates[0], end:dates.at(-1)!, portfolios:[single], monthly: 500,
  }, {AAA: prices(values, dates)}).series[0];
  expect(run([100,90,120,60,120,130,100]).recoveryDays).toBe(3);
  expect(run([100,90,120,60,119,125,90]).recoveryDays).toBe(4);
  expect(run([100,50,50,100,50,100,50]).recoveryDays).toBe(2);
  // The second 13% dip ties the first despite floating-point drift.
  expect(run([100,87,100,87,87]).recoveryDays).toBe(1);
  expect(run([100,90,120,60,119,110,100]).recoveryDays).toBeNull();
  expect(run([100,110,120,130,140,150,160]).recoveryDays).toBe(0);
});

it("uses the sample deviation of daily excess returns and ignores deposit size", () => {
  const rates = prices([3.66, 7.32, 9]);
  // 2024 is a leap year and the two intervals use only their starting rates.
  const a = .01 - .0001, b = -.005 - .0002;
  const expected = ((a + b) / 2) * Math.sqrt(252) / (Math.abs(a - b) / Math.sqrt(2));
  for (const monthly of [0, 5000]) {
    const result = backtest({...config, portfolios:[single], monthly}, {AAA: prices([100,101,100.495])});
    expect(sharpeRatios(result,rates)[0]).toBeCloseTo(expected, 10);
  }
});

it("accrues intervening weekends and handles a year boundary without using a future yield", () => {
  const dates = ["2023-12-29","2024-01-02","2024-01-03"];
  const result = backtest({...config, start:dates[0], end:dates[2], portfolios:[single]},
    {AAA: prices([100,101,99.99], dates)});
  const a = .01 - .05 * (3/365 + 1/366), b = -.01 - .03/366;
  const rates = prices([5,3],["2023-12-28","2024-01-02"]);
  expect(sharpeRatios(result,rates)[0]).toBeCloseTo((a + b) / 2 / ((a - b) / Math.sqrt(2)) * Math.sqrt(252), 10);
});

it("leaves Sharpe undefined for missing rates, stale rates and zero dispersion", () => {
  const result = backtest(config,quotes);
  expect(sharpeRatios(result,[])).toEqual([null,null,null]);
  expect(sharpeRatios(result,prices([5],[days[1]]))[0]).toBeNull();
  expect(sharpeRatios(result,prices([2],["2024-01-24"]))[0]).toBeNull();
  expect(sharpeRatios(result,prices([0,0]))[2]).toBeNull();
  expect(sharpeRatios(result,prices([0,0]))[0]).toBeGreaterThan(0);
});
