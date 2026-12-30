import { expect, it } from "vitest";
import { entryBudget } from "../../features/backtest/entry";
import { backtest, sharpeRatios, validateConfig, type Config, type EntryPlan, type Price } from "../../features/backtest/simulate";

const dates = ["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-05"];
const monthly = ["2024-01-12", "2024-02-01", "2024-03-01", "2024-04-01"];
const values = (prices: number[], days = dates): Price[] => prices.map((value, i) => ({date: days[i], value}));
const flat = {AAA: values(dates.map(() => 100))};
const zero = values(dates.map(() => 0));
const base = {name: "Test", holdings: [{symbol: "AAA", weight: 100}]};
const tier = (drop: number, amount = 100) => ({drop, amount});
const defaults: EntryPlan = {mode: "dip", reservePct: 0, months: 2, tiers: [tier(10)]};
function config(entry: Partial<EntryPlan>, options: Partial<Config> = {}): Config {
  return {
    start: dates[0], end: dates.at(-1)!, initial: 100, monthly: 0, rebalance: "never",
    portfolios: [{...base, entry: {...defaults, ...entry}}], ...options,
  };
}

it("keeps old setups identical to a zero-reserve lump sum, including when comparing to a staged run", () => {
  const orders = config({mode: "dca", months: 12}, {monthly: 10});
  const input = {...orders, portfolios: [
    base, {...base, name: "Explicit", entry: {...defaults, mode: "lump" as const}}, {...orders.portfolios[0], name: "DCA"},
  ]};
  const original = structuredClone(input);
  const history = {AAA: values([100,90,110,120,115])};
  const rates = values([3,4,5,6,7]);
  const result = backtest(input, history, rates);
  expect(result.sharpe).toEqual(sharpeRatios(result, rates));
  const [legacy, lump, dca] = result.series;
  expect({...lump, name: "Test"}).toEqual(legacy);
  expect(lump.cashBalances).toEqual([0,0,0,0,0]);
  expect(lump.entrySummary).toEqual({pending: 0, interest: 0, fills: [{date: dates[0], amount: 100, drop: null}]});
  expect(dca.entrySummary.pending).toBe(83.32);
  expect(dca.entrySummary.interest).toBeGreaterThan(0);
  expect(result.warnings).toEqual([]);
  expect(input).toEqual(original);
});

it("buys each installment at a shared month’s first close and allocates separate deposits without inflating returns", () => {
  const input = config({mode: "dca", months: 3, reservePct: 10}, {
    start: monthly[0], end: monthly[3], monthly: 100,
  });
  const result = backtest(input, {AAA: values([100,200,300,450], monthly)});
  const run = result.series[0];
  expect(run.entrySummary.fills).toEqual(monthly.slice(0,3).map(date => ({date, amount: 30, drop: null})));
  expect(run.cashBalances).toEqual([70,50,30,40]);
  expect(run.balances).toEqual([100,230,420,715]);
  expect(result.invested).toBe(400);
  expect(run.dailyReturns[1]).toBeCloseTo(90/230, 10);
  expect(run.entrySummary.pending).toBe(0);
});

it("watches the underlying before the test starts and fills crossed tiers once at the following close", () => {
  const input = config({tiers: [tier(5,20),tier(15,30),tier(25,50)]});
  const history = {AAA: values([100,85,90,75,100,60], ["2023-12-29", ...dates])};
  const run = backtest(input, history, zero).series[0];
  expect(run.entrySummary.fills).toEqual([
    {date: dates[1], amount: 20, drop: 5},
    {date: dates[1], amount: 30, drop: 15},
    {date: dates[3], amount: 50, drop: 25},
  ]);
  expect(run.cashBalances).toEqual([100,50,50,0,0]);
  expect(run.balances[1]).toBe(100);
  expect(run.balances[2]).toBeCloseTo(50 + 50 * 75/90);
  expect(run.balances.at(-1)).toBeCloseTo(50 * 60/90 + 50 * 60/100);
});

it("does not backfill orders when a tier triggers on the final date", () => {
  const run = backtest(config({}), {AAA: values([100,120,119,110,108])}, zero).series[0];
  expect(run.entrySummary).toEqual({pending: 100, interest: 0, fills: []});
  expect(run.cashBalances).toEqual(run.balances);
  expect(run.totalReturn).toBe(0);
});

it("uses the target-weight underlying’s running peak across its own shared sessions", () => {
  const basket = {name: "Pair", entry: defaults, holdings: [{symbol: "AAA", weight: 50}, {symbol: "BBB", weight: 50}]};
  // Equal-weight basket: +50% then −10%. The first 10% drop precedes the comparison window.
  const days = ["2023-11-30", "2023-12-29", ...dates];
  const result = backtest(config({}, {portfolios: [basket, {name: "Other", holdings: [{symbol:"CCC",weight:100}]}]}), {
    AAA: values([100,200,160,180,190,195,200], days), BBB: values(days.map(() => 100), days), CCC: flat.AAA,
  }, zero);
  expect(result.series[0].entrySummary.fills).toEqual([{date: dates[1], amount:100, drop:10}]);
});

it("supports scheduled and dip purchases at the same close without double counting capital", () => {
  const input = config({mode: "hybrid", tiers: [tier(5,30), tier(25,20)], reservePct:10});
  const run = backtest(input, {AAA: values([100,95,80,75,90])}, zero).series[0];
  expect(run.entrySummary.fills).toEqual([
    {date: dates[0], amount:20, drop:null},
    {date: dates[2], amount:20, drop:null},
    {date: dates[2], amount:30, drop:5},
    {date: dates[4], amount:20, drop:25},
  ]);
  expect(run.cashBalances).toEqual([80,80,30,30,10]);
  expect(run.balances.at(-1)).toBeCloseTo(20*.9+50*90/80+30);
  expect(run.entrySummary.pending).toBe(0);
});

it("protects pending principal from rebalancing and resets the reserve once all fills complete", () => {
  const input = config({mode: "hybrid", months: 3, tiers: [tier(5,20)], reservePct:20}, {
    start: monthly[0], end: monthly[3], rebalance: "monthly",
  });
  const run = backtest(input, {AAA: values([100,200,180,150], monthly)}).series[0];
  expect(run.cashBalances.slice(0,3)).toEqual([80,60,40]);
  expect(run.entrySummary.pending).toBe(0);
  expect(run.cashBalances.at(-1)).toBeCloseTo(run.balances.at(-1)!*.2);
});

it("respects Treasury availability, compounds interest until the purchase and leaves reserve interest behind", () => {
  const input = config({reservePct: 30, tiers: [tier(10,70)]});
  const rates = values([3.66,7.32,0,3.66,99]);
  const result = backtest(input, {AAA: values([100,90,100,100,100])}, rates);
  const run = result.series[0];
  const growth = 1.0001*1.0002;
  expect(run.entrySummary.fills[0].amount).toBeCloseTo(70*growth, 10);
  expect(run.cashBalances.at(-1)).toBeCloseTo(30*growth*1.0003, 10);
  expect(run.entrySummary.interest).toBeCloseTo(100*(growth-1)+30*growth*.0003, 10);
  expect(run.balances.at(-1)).toBeCloseTo(100+run.entrySummary.interest, 10);
  expect(result.warnings).toEqual([]);
});

it("omits interest only on uncovered holding intervals and never uses a later rate", () => {
  const rates = values([3.66],[dates[2]]);
  const result = backtest(config({}), flat, rates);
  expect(result.sharpe).toEqual([null]);
  expect(result.series[0].balances.slice(0,3)).toEqual([100,100,100]);
  expect(result.series[0].balances.at(-1)).toBeCloseTo(100*1.0001*1.0003, 10);
  expect(result.warnings).toHaveLength(1);
  expect(result.warnings[0]).toMatch(/Treasury/);
  const invested = backtest(config({mode:"dca"}), flat, values([0],["2024-01-24"]));
  expect(invested.warnings).toEqual([]);
});

it("rejects sub-cent contributions and spends every cent of a two-month DCA", () => {
  const plan = {mode: "dca" as const, months: 2};
  for (const input of [{initial: 1.045}, {monthly: .005}]) {
    expect(() => backtest(config(plan, input), flat, zero)).toThrow(/two decimal places/);
  }
  const run = backtest(config(plan, {initial: 1.05}), flat, zero).series[0];
  expect(run.entrySummary.fills.map(f => f.amount)).toEqual([.53, .52]);
  expect(run.entrySummary.pending).toBe(0);
  expect(run.cashBalances.at(-1)).toBe(0);
});

it("validates the rounded investable budget and preserves cent-level tier allocations", () => {
  expect(entryBudget(100.01,33.33)).toBe(66.68);
  const input = config({reservePct:33.33, tiers: [tier(5,10.23), tier(25,56.45)]}, {initial:100.01});
  const run = backtest(input, {AAA:values([100,75,75,75,75])}, zero).series[0];
  expect(run.entrySummary.pending).toBe(0);
  expect(run.cashBalances.at(-1)).toBeCloseTo(33.33);
  expect(run.balances.at(-1)).toBeCloseTo(100.01);
});

it.each<Partial<EntryPlan>>([
  {mode:"dca", months:1}, {mode:"hybrid", months:121}, {mode:"dca", months:2.5},
  {mode:"lump", reservePct:100}, {reservePct:-1}, {reservePct:NaN}, {reservePct:99.9999},
  {tiers:[]}, {tiers:[tier(5,0)]}, {tiers:[tier(1,-10), tier(3,110)]}, {tiers:[tier(5,NaN)]},
  {tiers:[tier(5,99.99)]}, {tiers:[tier(0)]}, {tiers:[tier(100)]}, {tiers:[tier(10,10),tier(10,90)]},
  {tiers:[tier(10,10),tier(5,90)]}, {tiers:[tier(10,19.999),tier(25,80.001)]},
  {mode:"hybrid"}, {mode:"hybrid", reservePct:50,tiers:[tier(5,60)]},
  {mode:"hybrid", months:12, tiers:[tier(10,99.89)]}, {mode:"dca", months:120, reservePct:99},
])("rejects invalid entry settings %#", entry => {
  expect(() => validateConfig(config(entry))).toThrow();
});
