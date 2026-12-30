import { hasSessionCoverage, hasSessionGap } from "../../charts/equitySessions";
import { monthIndex, validDate } from "../../lib/format";
import { cagrPct } from "../../lib/returns";
import { isPriceTicker } from "../../lib/ticker";
import { entryOrders, usesDipOrders, validateEntry, type EntryPlan, type EntrySummary } from "./entry";

export type { EntryPlan } from "./entry";

type Holding = { symbol: string; weight: number };
type Portfolio = { name: string; holdings: Holding[]; entry?: EntryPlan };
export type Config = {
  start: string;
  end: string;
  initial: number;
  monthly: number;
  rebalance: "never" | "monthly" | "quarterly" | "annually";
  portfolios: Portfolio[];
};
export type Price = { date: string; value: number };
export type Series = {
  name: string;
  balances: number[];
  cashBalances: number[];
  entrySummary: EntrySummary;
  totalReturn: number;
  cagr: number | null;
  maxDrawdown: number;
  recoveryDays: number | null;
  dailyReturns: number[];
  annual: { year: number; value: number; partial: boolean }[];
};
export type Result = {
  dates: string[];
  invested: number;
  series: Series[];
  warnings: string[];
  sharpe?: (number | null)[];
};

export const earliest = "1900-01-01";
const frequency = { never: Infinity, monthly: 1, quarterly: 3, annually: 12 };
const day = 86_400_000;
const drawdownTolerance = 1e-10; // Percentage points.

export const validWeight = (weight: number) => Number.isFinite(weight) && weight > 0 && weight <= 100;
// Allow half a basis point for rounded allocations and a tiny floating-point error.
export const fullyAllocated = (total: number) => Math.abs(total - 100) <= .005 + 1e-9;

export function validateConfig(config: Config) {
  const { start, end, initial, monthly, rebalance, portfolios } = config;
  if (!validDate(start) || !validDate(end) || start < earliest) {
    throw new Error("Enter valid dates from 1900 onward.");
  }
  if (start >= end) throw new Error("Start date must be before the end date.");
  if (!Number.isFinite(initial) || initial < 1 || initial > 1e9) throw new Error("Start with $1 to $1 billion.");
  if (!Number.isFinite(monthly) || monthly < 0 || monthly > 1e9) throw new Error("Monthly deposits must be $0 to $1 billion.");
  if ([initial, monthly].some(amount => amount !== Math.round(amount * 100) / 100)) {
    throw new Error("Enter the initial investment and monthly deposit with up to two decimal places.");
  }
  if (!Object.hasOwn(frequency, rebalance)) throw new Error("Choose a rebalancing schedule.");
  if (!Array.isArray(portfolios) || portfolios.length < 1 || portfolios.length > 3) {
    throw new Error("Compare one to three portfolios.");
  }
  const names = new Set<string>();
  for (const { name, holdings, entry } of portfolios) {
    const label = name.trim();
    if (!label || label.length > 30) throw new Error("Give each portfolio a name of 1 to 30 characters.");
    if (names.has(label.toUpperCase())) throw new Error("Give each portfolio a different name.");
    names.add(label.toUpperCase());
    if (!Array.isArray(holdings) || holdings.length < 1 || holdings.length > 10) {
      throw new Error("Use one to ten holdings in " + label + ".");
    }
    const seen = new Set<string>();
    let total = 0;
    for (const { symbol, weight } of holdings) {
      if (!isPriceTicker(symbol)) throw new Error("Enter a valid ticker for every holding in " + label + ".");
      if (seen.has(symbol)) throw new Error(symbol + " appears twice in " + label + ".");
      seen.add(symbol);
      if (!validWeight(weight)) {
        throw new Error("Enter a weight above 0% and up to 100% for " + symbol + " in " + label + ".");
      }
      total += weight;
    }
    if (!fullyAllocated(total)) throw new Error("Weights in " + label + " must total 100%.");
    if (entry !== undefined) validateEntry(entry, initial, label);
  }
}

export function portfolioSymbols(config: Config) {
  return [...new Set(config.portfolios.flatMap(p => p.holdings.map(h => h.symbol)))];
}

export function needsCashRates(config: Config) {
  return config.portfolios.some(({entry}) => entry && (entry.mode !== "lump" || entry.reservePct > 0));
}

function commonSessions(config: Config, histories: Record<string, Price[]>) {
  const bySymbol = new Map<string, Map<string, number>>();
  // Dip orders need earlier peaks. Only the selected dates count toward shared coverage.
  const warmup = new Set(config.portfolios.flatMap(({entry, holdings}) =>
    entry && usesDipOrders(entry.mode) ? holdings.map(h => h.symbol) : []));
  const coverage: { symbol: string; first: string; last: string }[] = [];
  const union = new Set<string>();
  const warnings: string[] = [];
  for (const symbol of portfolioSymbols(config)) {
    const history = histories[symbol];
    if (!history?.length) throw new Error("No adjusted prices available for " + symbol + ".");
    const prices = new Map<string, number>();
    const includeEarlier = warmup.has(symbol);
    let first = "", previous = "";
    for (const {date, value} of history) {
      if (date > config.end || (!includeEarlier && date < config.start)) continue;
      if (date <= previous || (!union.has(date) && !validDate(date)) || !Number.isFinite(value) || value <= 0) {
        throw new Error("Invalid adjusted price history for " + symbol + ".");
      }
      prices.set(date, value);
      union.add(date);
      if (!first && date >= config.start) first = date;
      previous = date;
    }
    if (!first) throw new Error("No prices for " + symbol + " in this date range.");
    coverage.push({symbol, first, last: previous});
    bySymbol.set(symbol, prices);
  }
  const calendars = [...bySymbol.values()];
  const dates = [...calendars[0].keys()].filter(date => date >= config.start && calendars.every(map => map.has(date)));
  if (dates.length < 2) throw new Error("Choose a period with at least two shared trading dates.");
  const first = dates[0], last = dates[dates.length - 1];
  // A missing session can move the first common date past even the latest listing date.
  const start = coverage.map(c => c.first).sort().at(-1)!;
  const end = coverage.map(c => c.last).sort()[0];
  if (config.start !== earliest && Date.parse(start) - Date.parse(config.start) > 4 * day) {
    const limited = coverage.filter(c => c.first === start).map(c => c.symbol);
    warnings.push("Shared history starts on " + first + " due to " + limited.join(", ") + ".");
  }
  if (Date.parse(config.end) - Date.parse(end) > 4 * day) {
    const limited = coverage.filter(c => c.last === end).map(c => c.symbol);
    warnings.push("Shared history ends on " + last + " due to " + limited.join(", ") + ".");
  }
  const skipped = [...union].filter(d => d >= start && d <= end).length - dates.length;
  if (skipped) warnings.push("Skipped " + skipped + (skipped === 1 ? " session" : " sessions") + " with missing prices.");
  const assets = new Map([...bySymbol].map(([symbol, prices]) => [
    symbol, {prices, closes: dates.map(date => prices.get(date)!)},
  ]));
  return { dates, warnings, assets };
}

// The yield is an annual percentage. Accrue it over actual calendar days,
// using the last rate available at the start of each close-to-close interval.
function treasuryReturns(dates: string[], rates: Price[]) {
  const cash: (number | null)[] = [];
  let quote = -1;
  for (let i = 1; i < dates.length; i++) {
    const start = dates[i - 1], end = dates[i];
    while (quote + 1 < rates.length && rates[quote + 1].date <= start) quote++;
    const rate = rates[quote];
    const from = Date.parse(start), to = Date.parse(end);
    if (!rate || !Number.isFinite(rate.value) || !validDate(rate.date)
        || from - Date.parse(rate.date) > 7 * day || to - from > 7 * day) {
      cash.push(null);
      continue;
    }
    const year = Number(start.slice(0, 4));
    const jan = Date.UTC(year, 0), next = Date.UTC(year + 1, 0);
    let fraction = (Math.min(next, to) - from) / (next - jan);
    if (to > next) fraction += (to - next) / (Date.UTC(year + 2, 0) - next);
    cash.push(rate.value / 100 * fraction);
  }
  return cash;
}

type ReturnSeries = Pick<Series, "dailyReturns">;

// The union of several tickers cannot reveal days missing from every feed.
// Check each year's returns separately, including its first close-to-close move.
function sparseYears(dates: string[]) {
  const sparse = new Set<number>();
  let first = 0, from = Date.parse(dates[0]), previous = from;
  for (let i = 1; i < dates.length; i++) {
    const current = Date.parse(dates[i]);
    const year = dates[i].slice(0, 4);
    if (hasSessionGap(previous, current)) sparse.add(Number(year));
    if (i === dates.length - 1 || !dates[i + 1].startsWith(year)) {
      // Allow two extra closures for short periods containing holiday weekends.
      const minimum = Math.floor(240 * (current - from) / (365 * day)) - 2;
      if (!hasSessionCoverage(i - first, minimum, from, current)) sparse.add(Number(year));
      first = i;
      from = current;
    }
    previous = current;
  }
  return sparse;
}

export function sharpeRatios({dates, series}: { dates: string[]; series: ReturnSeries[] }, rates: Price[]) {
  if (sparseYears(dates).size) return series.map(() => null);
  return excessReturnRatios(series, treasuryReturns(dates, rates));
}

function excessReturnRatios(series: ReturnSeries[], cash: (number | null)[]) {
  return series.map(({dailyReturns}) => {
    const n = dailyReturns.length;
    if (n < 2 || n !== cash.length) return null;
    let mean = 0, sumSquares = 0;
    for (let i = 0; i < n; i++) {
      const rate = cash[i];
      if (rate == null) return null;
      const excess = dailyReturns[i] - rate;
      const delta = excess - mean;
      mean += delta / (i + 1);
      sumSquares += delta * (excess - mean);
    }
    const deviation = Math.sqrt(sumSquares / (n - 1));
    return deviation > 1e-12 ? Math.sqrt(252) * mean / deviation : null;
  });
}

type Inputs = {
  dates: string[];
  sparse: ReadonlySet<number>;
  months: number[];
  assets: Map<string, {prices: Map<string, number>; closes: number[]}>;
  cashReturns: (number | null)[];
};

function simulate(portfolio: Portfolio, config: Config, {dates, months, assets, cashReturns, sparse}: Inputs): Series {
  const total = portfolio.holdings.reduce((sum, h) => sum + h.weight, 0);
  const basket = portfolio.holdings.map(({symbol, weight}) => ({
    ...assets.get(symbol)!, target: weight / total,
  }));
  const {orders, reserve, budget} = entryOrders(portfolio.entry, config.initial, dates, months, basket);
  const entrySummary: EntrySummary = {interest: 0, pending: budget, fills: []};
  let pendingCents = Math.round(budget * 100);
  let cash = config.initial;
  let cashGrowth = 1;
  // All pending orders earn the same compounded yield from the first close.
  // Transfer each order's interest with its principal, leaving reserve cash alone.
  function buy(index: number) {
    let invested = 0;
    for (const order of orders.get(index) ?? []) {
      pendingCents -= Math.round(order.amount * 100);
      const amount = !pendingCents && !reserve ? cash : Math.min(cash, order.amount * cashGrowth);
      cash -= amount;
      invested += amount;
      entrySummary.fills.push({date: dates[index], amount, drop: order.drop});
    }
    return invested;
  }
  const upfront = buy(0);
  const positions = basket.map(({closes, target}) => ({closes, target, value: upfront * target}));
  const period = frequency[config.rebalance];
  const balances = [config.initial], cashBalances = [cash];
  const annual: Series["annual"] = [];
  const dailyReturns: number[] = [];
  let wealth = 1, peak = 1, yearStart = 1;
  let maxDrawdown = 0, trough = 0, recovered = 0;
  for (let i = 1; i < dates.length; i++) {
    // The previous close's positions earn the entire interval return before any trades or deposits.
    const rate = cashReturns[i - 1] ?? 0;
    const interest = cash * rate;
    cash += interest;
    cashGrowth *= 1 + rate;
    entrySummary.interest += interest;
    let gain = interest;
    for (const asset of positions) {
      const change = asset.value * (asset.closes[i] / asset.closes[i - 1] - 1);
      asset.value += change;
      gain += change;
    }
    const daily = gain / balances[i - 1];
    dailyReturns.push(daily);
    wealth *= 1 + daily;
    peak = Math.max(peak, wealth);
    // Ignore rounding drift at both the first deepest trough and the recovery.
    const drawdown = 100 * (wealth / peak - 1);
    if (drawdown < maxDrawdown - drawdownTolerance) {
      maxDrawdown = drawdown;
      trough = i;
      recovered = -1;
    } else if (drawdown >= -drawdownTolerance && recovered < 0) {
      recovered = i;
    }

    const deposit = months[i] !== months[i - 1] ? config.monthly : 0;
    const balance = balances[i - 1] + gain + deposit;
    if (!Number.isFinite(balance) || balance <= 0 || !Number.isFinite(wealth)) {
      throw new Error("Cannot calculate returns for " + portfolio.name + " on " + dates[i] + ".");
    }
    balances.push(balance);
    const purchase = buy(i) + deposit * (1 - reserve);
    cash += deposit * reserve;
    const rebalance = Math.floor(months[i] / period) !== Math.floor(months[i - 1] / period);
    // A periodic rebalance may redistribute invested assets but may not consume pending orders.
    if (rebalance && !pendingCents) cash = balance * reserve;
    cashBalances.push(cash);
    for (const asset of positions) {
      asset.value = rebalance ? (balance - cash) * asset.target : asset.value + purchase * asset.target;
    }

    const year = Math.floor(months[i] / 12);
    if (i === dates.length - 1 || Math.floor(months[i + 1] / 12) !== year) {
      const yearEnd = new Date(year + "-12-31");
      while (yearEnd.getUTCDay() === 0 || yearEnd.getUTCDay() === 6) yearEnd.setUTCDate(yearEnd.getUTCDate() - 1);
      const partial = sparse.has(year) || config.start > year + "-01-01" || dates[0] > year + "-01-04"
        || dates[i] < yearEnd.toISOString().slice(0, 10);
      annual.push({ year, value: 100 * (wealth / yearStart - 1), partial });
      yearStart = wealth;
    }
  }
  entrySummary.pending = pendingCents / 100;
  return {
    name: portfolio.name.trim(), balances, cashBalances, entrySummary, dailyReturns, annual, maxDrawdown,
    recoveryDays: recovered < 0 ? null : (Date.parse(dates[recovered]) - Date.parse(dates[trough])) / day,
    totalReturn: 100 * (wealth - 1),
    cagr: cagrPct(wealth, Date.parse(dates[0]), Date.parse(dates[dates.length - 1])),
  };
}

export function backtest(config: Config, histories: Record<string, Price[]>, rates: Price[] = []): Result {
  validateConfig(config);
  const {dates, warnings, assets} = commonSessions(config, histories);
  const months = dates.map(monthIndex);
  const contributions = months.filter((m, i) => i > 0 && m !== months[i - 1]).length;
  if (config.monthly && contributions < months[months.length - 1] - months[0]) {
    warnings.push("Months without a shared trading date have no deposit.");
  }
  const invested = config.initial + config.monthly * contributions;
  const cashReturns = needsCashRates(config) ? treasuryReturns(dates, rates) : [];
  const sparse = sparseYears(dates);
  if (sparse.size) {
    warnings.push("Too few daily prices for Sharpe. Drawdowns and recoveries reflect only the available closes.");
  }
  const series = config.portfolios.map(p => simulate(p, config, {dates, months, assets, cashReturns, sparse}));
  if (cashReturns.some((rate, i) => rate == null && series.some(s => s.cashBalances[i] > 0))) {
    warnings.push("Missing Treasury rates. Cash earned no interest for uncovered periods.");
  }
  const sharpe = !cashReturns.length ? undefined : sparse.size ? series.map(() => null) : excessReturnRatios(series, cashReturns);
  return { dates, invested, series, warnings, sharpe };
}
