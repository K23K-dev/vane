import { money, validDate } from "../../lib/format";
import type { Config, Price } from "./simulate";

export type EntryPlan = {
  mode: "lump" | "dca" | "dip" | "hybrid";
  reservePct: number;
  months: number;
  tiers: { drop: number; amount: number }[];
};

type Order = { amount: number; drop: number | null };
type Portfolio = Config["portfolios"][number];
export type EntrySummary = {
  interest: number;
  pending: number;
  fills: (Order & {date: string})[];
};

export const usesDipOrders = (mode: EntryPlan["mode"]) => mode === "dip" || mode === "hybrid";
export const usesMonthlyOrders = (mode: EntryPlan["mode"]) => mode === "dca" || mode === "hybrid";

export function entryBudget(initial: number, reservePct: number) {
  return Math.round(initial * (100 - reservePct) + 1e-8) / 100;
}

export function validateEntry(plan: EntryPlan, initial: number, name: string) {
  if (!plan || !["lump", "dca", "dip", "hybrid"].includes(plan.mode)) {
    throw new Error("Choose an entry strategy for " + name + ".");
  }
  const { mode, reservePct, months, tiers } = plan;
  if (!Number.isFinite(reservePct) || reservePct < 0 || reservePct >= 100) {
    throw new Error("Cash reserve in " + name + " must be at least 0% and below 100%.");
  }
  const budget = entryBudget(initial, reservePct);
  if (!budget) throw new Error("Leave at least one cent to invest in " + name + ".");
  const available = Math.round(budget * 100);
  if (usesMonthlyOrders(mode) && (!Number.isInteger(months) || months < 2 || months > 120)) {
    throw new Error("Choose 2 to 120 whole months for " + name + ".");
  }
  if (mode === "dca" && available < months) {
    throw new Error("Leave at least one cent per scheduled purchase in " + name + ".");
  }
  if (!usesDipOrders(mode)) return;
  if (!Array.isArray(tiers) || !tiers.length || tiers.length > 10) {
    throw new Error("Use one to ten dip tiers in " + name + ".");
  }
  let previous = 0;
  let cents = 0;
  for (const tier of tiers) {
    if (!tier || !Number.isFinite(tier.drop) || tier.drop <= previous || tier.drop >= 100) {
      throw new Error("Enter increasing drops above 0% and below 100% in " + name + ".");
    }
    if (!Number.isFinite(tier.amount) || tier.amount < .01 || Math.abs(tier.amount - Math.round(tier.amount * 100) / 100) > 1e-8) {
      throw new Error("Enter a positive dollar amount with up to two decimals for each tier in " + name + ".");
    }
    previous = tier.drop;
    cents += Math.round(tier.amount * 100);
  }
  if (mode === "dip" && cents !== available) {
    throw new Error("Dip orders in " + name + " must total " + money(budget) + " after the cash reserve.");
  }
  if (mode === "hybrid" && available - cents < months) {
    throw new Error("Keep dip orders in " + name + " below " + money(budget) + " and leave one cent or more per scheduled buy.");
  }
}

// Track the underlying target-weight basket independently of deposits, cash and
// trades. Warm up on all available shared history of these holdings only.
function basketDrops(portfolio: Portfolio, histories: Record<string, Price[]>, end: string) {
  const total = portfolio.holdings.reduce((sum, h) => sum + h.weight, 0);
  const assets = portfolio.holdings.map(({symbol, weight}) => {
    const prices = new Map<string, number>();
    let last = "";
    for (const {date, value} of histories[symbol]) {
      if (date > end) continue;
      if (date <= last || !validDate(date) || !Number.isFinite(value) || value <= 0) {
        throw new Error("Invalid adjusted price history for " + symbol + ".");
      }
      last = date;
      prices.set(date, value);
    }
    return { prices, weight: weight / total };
  });
  const drops = new Map<string, number>();
  let previous = "";
  let relativeToPeak = 1;
  for (const date of assets[0].prices.keys()) {
    if (!assets.every(asset => asset.prices.has(date))) continue;
    if (previous) {
      let gain = 0;
      for (const {prices, weight} of assets) gain += weight * (prices.get(date)! / prices.get(previous)! - 1);
      relativeToPeak = Math.min(1, relativeToPeak * (1 + gain));
    }
    drops.set(date, (1 - relativeToPeak) * 100);
    previous = date;
  }
  return drops;
}

export function entryOrders(portfolio: Portfolio, initial: number, dates: string[], months: number[],
  histories: Record<string, Price[]>) {
  const plan = portfolio.entry;
  const reserve = (plan?.reservePct ?? 0) / 100;
  const budget = plan && reserve ? entryBudget(initial, plan.reservePct) : initial;
  const orders = new Map<number, Order[]>();
  function place(index: number, amount: number, drop: number | null = null) {
    const fills = orders.get(index) ?? [];
    fills.push({amount, drop});
    orders.set(index, fills);
  }
  const tiers = plan && usesDipOrders(plan.mode) ? plan.tiers : [];
  if (!plan || plan.mode === "lump") place(0, budget);
  else if (usesMonthlyOrders(plan.mode)) {
    // Split whole cents evenly, putting rounding remainders in earlier months.
    let cents = Math.round(budget * 100) - tiers.reduce((sum, t) => sum + Math.round(t.amount * 100), 0);
    let remaining = plan.months;
    for (let i = 0; i < dates.length && cents > 0; i++) {
      if (i && months[i] === months[i - 1]) continue;
      const purchase = Math.ceil(cents / remaining);
      place(i, purchase / 100);
      cents -= purchase;
      remaining--;
    }
  }
  if (tiers.length) {
    const drops = basketDrops(portfolio, histories, dates[dates.length - 2]);
    let next = 0;
    for (let i = 1; i < dates.length && next < tiers.length; i++) {
      // Even when already in a dip at entry, trade one shared close after observing it.
      const signal = drops.get(dates[i - 1])!;
      while (next < tiers.length && signal + 1e-10 >= tiers[next].drop) {
        const tier = tiers[next++];
        place(i, tier.amount, tier.drop);
      }
    }
  }
  return { orders, reserve, budget };
}
