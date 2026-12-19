export const MAX_YEARS = 50;

export type Plan = {
  initial: number;
  monthly: number;
  years: number;
  increase: number;
  inflation: number;
  low: number;
  base: number;
  high: number;
  goal: number;
};

export type Point = {
  month: number;
  contributed: number;
  low: number;
  base: number;
  high: number;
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
  for (const field of ["low", "base", "high"] as const) check(field, -50, 50, "Enter -50% to 50%.");
  if (!errors.base && !errors.low && plan.low > plan.base) errors.low = "Use the base rate or lower.";
  if (!errors.base && !errors.high && plan.high < plan.base) errors.high = "Use the base rate or higher.";
  return errors;
}

// All rates are effective annual percentages. Keep full precision between deposits.
export function project(plan: Plan, real: boolean): Point[] {
  if (Object.keys(issues(plan)).length) return [];
  const { initial, monthly, years, increase, inflation } = plan;
  const monthlyFactor = (rate: number) => (1 + rate / 100) ** (1 / 12);
  const prices = real ? monthlyFactor(inflation) : 1;
  const low = monthlyFactor(plan.low) / prices;
  const base = monthlyFactor(plan.base) / prices;
  const high = monthlyFactor(plan.high) / prices;

  const points = [{month: 0, contributed: initial, low: initial, base: initial, high: initial}];
  for (let month = 1; month <= years * 12; month++) {
    const prior = points[month - 1];
    const raises = Math.floor((month - 1) / 12);
    // Each deposit enters at month-end, in the same dollars as that month's balance.
    const deposit = monthly * (1 + increase / 100) ** raises / prices ** month;
    points.push({
      month, contributed: prior.contributed + deposit,
      low: prior.low * low + deposit,
      base: prior.base * base + deposit,
      high: prior.high * high + deposit,
    });
  }
  return points;
}
