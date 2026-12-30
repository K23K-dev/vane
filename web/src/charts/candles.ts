import type { Observation } from "../lib/market";

export const intradayIntervalMs = 5 * 60_000;
export type Prices = Observation & { open: number; high: number; low: number };
export type Candle = Prices & { startDate: string; startTime?: string; slot: number; closing_print?: boolean };
export type CandleChart = { bars: Candle[]; slots: number };
type Grouping = { interval: string; slots: number; slot: (date: Date, index: number) => number };

const dayMs = 86_400_000;
const monday = Date.UTC(1970, 0, 5);
export const week = (date: Date) => Math.floor((date.getTime() - monday) / (7 * 86_400_000));
const month = (date: Date) => date.getUTCFullYear() * 12 + date.getUTCMonth();
type Period = [string, (date: Date) => number];
const shortPeriods: Period[] = [
  ["Weekly", week],
  ["2 weeks", date => Math.floor(week(date) / 2)],
  ["Monthly", month],
];
const longPeriods: Period[] = [
  ["Quarterly", date => Math.floor(month(date) / 3)],
  ["6 months", date => Math.floor(month(date) / 6)],
  ["Yearly", date => date.getUTCFullYear()],
];
const periods = [...shortPeriods, ...longPeriods];
const marketPeriods: Period[] = [
  ...shortPeriods, ["2 months", date => Math.floor(month(date) / 2)], ...longPeriods,
];
// Bitcoin trades every UTC day, so short calendar buckets never introduce weekend gaps.
const bitcoinPeriods: Period[] = [
  ["Daily", date => date.getTime() / dayMs],
  ["2 days", date => Math.floor(date.getTime() / (2 * 86_400_000))],
  ["3 days", date => Math.floor(date.getTime() / (3 * 86_400_000))],
  ...marketPeriods,
];

// Allow about two pixels for a candle body and one for the gap.
export function marketCandleLimit(width: number) {
  return Math.max(64, Math.min(360, Math.floor(width / 3)));
}

function grouping(dates: Date[], limit: number, market?: "stocks" | "bitcoin"): Grouping {
  const first = dates[0];
  const last = dates[dates.length - 1];
  function bucket(interval: string, period: (date: Date) => number): Grouping {
    const start = period(first);
    const slots = period(last) - start + 1;
    return { interval, slots, slot: date => period(date) - start };
  }
  if (market !== "bitcoin" && dates.length <= limit) {
    return { interval: "Daily", slots: dates.length, slot: (_, index) => index };
  }
  const choices = market === "bitcoin" ? bitcoinPeriods : market === "stocks" ? marketPeriods : periods;
  for (const [interval, period] of choices) {
    const group = bucket(interval, period);
    if (group.slots <= limit) return group;
  }
  const start = first.getUTCFullYear();
  const years = last.getUTCFullYear() - start + 1;
  const size = Math.ceil(years / limit);
  return {
    interval: size + " years", slots: Math.ceil(years / size),
    slot: date => Math.floor((date.getUTCFullYear() - start) / size),
  };
}

export function hasPrices(point: Observation): point is Prices {
  const { open, high, low, value } = point;
  return open != null && low != null && high != null && [open, high, low, value].every(Number.isFinite)
    && low > 0 && low <= open && open <= high && low <= value && value <= high;
}

/** Group the visible sessions only. Missing or incomplete periods keep their horizontal space. */
export function groupCandles(history: Observation[], maxBars: number, market?: "stocks" | "bitcoin") {
  const bars: Candle[] = [];
  const limit = Math.floor(maxBars);
  const dates = history.map(point => new Date(point.date));
  // A malformed or unordered date cannot safely be assigned to a calendar bucket.
  if (!dates.length || !(limit > 0) || dates.some((date, i) => !Number.isFinite(date.getTime())
    || date.toISOString().slice(0, 10) !== history[i].date || (i > 0 && date <= dates[i - 1]))) {
    return { bars, interval: "Daily", slotDates: [] };
  }
  const { interval, slots, slot } = grouping(dates, limit, market);
  // Label the time axis even when a close has no matching open, high or low.
  const slotDates = new Array<string | undefined>(slots);
  let previous = -1;
  let current: Candle | undefined;
  for (const [i, point] of history.entries()) {
    const index = slot(dates[i], i);
    slotDates[index] = point.date;
    // A missing UTC day can truncate either side of a period boundary.
    // The leading and trailing partial periods of the requested range are valid.
    const gap = market === "bitcoin" && i > 0 && dates[i].getTime() - dates[i - 1].getTime() > dayMs;
    if (gap && slot(new Date(dates[i - 1].getTime() + dayMs), i) === previous) current = undefined;
    if (index !== previous && current) bars.push(current);
    if (!hasPrices(point) || (gap && slot(new Date(dates[i].getTime() - dayMs), i) === index)) {
      // No later session in this same bucket can restore its missing prices.
      current = undefined;
    } else if (index !== previous) {
      current = { ...point, startDate: point.date, slot: index };
    } else if (current) {
      current.high = Math.max(current.high, point.high);
      current.low = Math.min(current.low, point.low);
      current.date = point.date;
      current.value = point.value;
    }
    previous = index;
  }
  if (current) bars.push(current);
  return { bars, interval, slotDates };
}
