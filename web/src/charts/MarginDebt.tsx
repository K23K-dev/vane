import { signedPct } from "../lib/format";
import type { Observation } from "../lib/market";

export function debtAmount(value: number | null) {
  if (value == null) return "—";
  return value >= 1e12 ? "$" + (value / 1e12).toFixed(2) + "T" : "$" + (value / 1e9).toFixed(1) + "B";
}

function monthOf(date: string) {
  return Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7));
}

function growth(value: number, base?: number) {
  return base && base > 0 ? 100 * (value / base - 1) : null;
}

type Reading = {
  balance: number;
  monthly: number | null;
  annual: number | null;
  spy: number | null;
  rank: number | null;
};

export function marginSeries(history: Observation[], prices: Observation[] = []) {
  const balances = new Map<number, number>();
  const closes = new Map<number, number>();
  const readings = new Map<string, Reading>();
  const annual: Observation[] = [];
  // The chronologically last SPY close can precede FINRA's calendar month-end.
  for (const {date, value} of prices) {
    if (Number(date.slice(8)) < 25) continue;
    const next = new Date(Date.parse(date) + 4 * 86_400_000);
    if (next.getUTCMonth() + 1 !== Number(date.slice(5, 7))) closes.set(monthOf(date), value);
  }
  for (const {date, value} of history) {
    const month = monthOf(date);
    const yoy = growth(value, balances.get(month - 12));
    const close = closes.get(month);
    const spy = close == null ? null : growth(close, closes.get(month - 12));
    // Rank against exactly 120 preceding monthly growth rates, even on a short chart.
    let rank = null;
    if (yoy != null) {
      if (annual.length >= 120 && monthOf(annual[annual.length - 120].date) === month - 120) {
        const below = annual.slice(-120).filter(previous => previous.value < yoy).length;
        rank = Math.round(100 * below / 120);
      }
      annual.push({date, value: yoy});
    }
    readings.set(date, { balance: value, monthly: growth(value, balances.get(month - 1)), annual: yoy, spy, rank });
    balances.set(month, value);
  }
  return { annual, readings };
}

export function MarginStats({ reading, compare }: { reading: Reading; compare: boolean }) {
  const { annual, spy, rank } = reading;
  const gap = annual != null && spy != null ? annual - spy : null;
  return <dl className="market-context margin-stats" aria-label="Annual growth comparison" data-compare={compare}>
    <div><dt>Debt YoY</dt><dd>{signedPct(annual)}</dd></div>
    <div><dt>SPY YoY</dt><dd>{signedPct(spy)}</dd></div>
    <div><dt>Growth gap</dt><dd>{gap == null ? "—" : (gap > 0 ? "+" : "") + gap.toFixed(2) + " pp"}</dd></div>
    <div><dt>10Y percentile</dt><dd>{rank == null ? "—" : rank + "%"}</dd></div>
  </dl>;
}

export function marginPath(points: Observation[], x: (point: Observation) => number, y: (value: number) => number,
  get: (point: Observation) => number | null | undefined) {
  let path = "";
  let previous = -1;
  for (const point of points) {
    const value = get(point);
    if (value == null) continue;
    const month = monthOf(point.date);
    path += (previous === month - 1 ? "L" : "M") + x(point).toFixed(2) + "," + y(value).toFixed(2);
    previous = month;
  }
  return path;
}
