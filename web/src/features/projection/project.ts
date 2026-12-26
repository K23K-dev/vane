import { fullyAllocated, validWeight, type Config } from "../backtest/simulate";

export const MAX_YEARS = 50;
const interval: Record<Config["rebalance"], number> = {never: Infinity, annually: 12, quarterly: 3, monthly: 1};

export type Plan = {
  initial: number;
  monthly: number;
  years: number;
  increase: number;
  inflation: number;
  goal: number;
};

export type Point = {
  month: number;
  contributed: number;
  balance: number;
  balances: number[];
};

export function issues(plan: Plan): Partial<Record<keyof Plan, string>> {
  const errors: Partial<Record<keyof Plan, string>> = {};
  function check(field: keyof Plan, min: number, max: number, message: string) {
    const n = plan[field];
    if (!Number.isFinite(n) || n < min || n > max) errors[field] = message;
  }
  check("initial", 0, 1e9, "Enter $0 to $1 billion.");
  check("monthly", 0, 1e9, "Enter $0 to $1 billion.");
  check("goal", 1, 1e12, "Enter $1 to $1 trillion.");
  if (!Number.isInteger(plan.years) || plan.years < 1 || plan.years > MAX_YEARS) {
    errors.years = `Enter 1 to ${MAX_YEARS} whole years.`;
  }
  check("increase", 0, 25, "Enter 0% to 25%.");
  check("inflation", 0, 25, "Enter 0% to 25%.");
  return errors;
}

export function firstHit(points: Point[], goal: number): number | undefined {
  const cents = Math.round(goal * 100);
  return points.find(p => Math.round(p.balance * 100) >= cents)?.month;
}

export function forecast(
  plan: Plan, real: boolean, holdings: {weight: number; rate: number}[], rebalance: Config["rebalance"],
): {points: Point[]; cagr: number} {
  if (Object.keys(issues(plan)).length || !Object.hasOwn(interval, rebalance) ||
      !Array.isArray(holdings) || !holdings.length || holdings.length > 10 ||
      holdings.some(h => !validWeight(h?.weight) || !Number.isFinite(h.rate) || h.rate < -50 || h.rate > 50)) {
    return {points: [], cagr: 0};
  }
  const total = holdings.reduce((sum, h) => sum + h.weight, 0);
  if (!fullyAllocated(total)) return {points: [], cagr: 0};

  const weights = holdings.map(h => h.weight / total);
  const factors = holdings.map(h => (1 + h.rate / 100) ** (1 / 12));
  const horizon = plan.years * 12;
  const cycle = interval[rebalance];
  let balances = weights.map(w => plan.initial * w);
  let contributed = plan.initial;
  const points: Point[] = [{month: 0, contributed, balance: plan.initial, balances}];
  for (let month = 1; month <= horizon; month++) {
    const prices = real ? (1 + plan.inflation / 100) ** (month / 12) : 1;
    const deposit = plan.monthly * (1 + plan.increase / 100) ** Math.floor((month - 1) / 12);
    // Grow each position first. New deposits always buy at target weights.
    balances = balances.map((value, i) => value * factors[i] + deposit * weights[i]);
    const balance = balances.reduce((sum, value) => sum + value, 0);
    if (month % cycle === 0) balances = weights.map(w => balance * w);

    // Deflate payments when they arrive and positions at the reporting date.
    contributed += deposit / prices;
    points.push({month, contributed, balance: balance / prices, balances: balances.map(value => value / prices)});
  }

  // Annualize one nominal lump-sum cycle independently of deposits, even with a $0 start.
  const months = Math.min(cycle, horizon);
  const growth = holdings.reduce((sum, h, i) => sum + weights[i] * (1 + h.rate / 100) ** (months / 12), 0);
  const cagr = 100 * (growth ** (12 / months) - 1);
  return {points, cagr: Math.abs(cagr) < 1e-9 ? 0 : cagr};
}
