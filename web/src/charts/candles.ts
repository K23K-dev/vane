import type { Observation } from "../lib/market";

export const intradayIntervalMs = 5 * 60_000;
export type Prices = Observation & { open: number; high: number; low: number };
export type Candle = Prices & { startDate: string; slot: number };
export type CandleChart = { bars: Candle[]; slots: number };
type Grouping = { interval: string; slots: number; slot: (date: Date, index: number) => number };

const monday = Date.UTC(1970, 0, 5);
const week = (date: Date) => Math.floor((date.getTime() - monday) / (7 * 86_400_000));
const month = (date: Date) => date.getUTCFullYear() * 12 + date.getUTCMonth();
export const calendarPeriod = {Weekly: week, Monthly: month};
const periods: [string, (date: Date) => number][] = [
  ["Weekly", week],
  ["2 weeks", date => Math.floor(week(date) / 2)],
  ["Monthly", month],
  ["Quarterly", date => Math.floor(month(date) / 3)],
  ["6 months", date => Math.floor(month(date) / 6)],
  ["Yearly", date => date.getUTCFullYear()],
];

function grouping(dates: Date[], limit: number | keyof typeof calendarPeriod): Grouping {
  const first = dates[0];
  const last = dates[dates.length - 1];
  function bucket(interval: string, period: (date: Date) => number): Grouping {
    const start = period(first);
    const slots = period(last) - start + 1;
    return { interval, slots, slot: date => period(date) - start };
  }
  if (typeof limit === "string") return bucket(limit, calendarPeriod[limit]);
  if (dates.length <= limit) return { interval: "Daily", slots: dates.length, slot: (_, index) => index };
  for (const [interval, period] of periods) {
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
export function groupCandles(history: Observation[], maxBars: number | keyof typeof calendarPeriod) {
  const bars: Candle[] = [];
  const limit = typeof maxBars === "number" ? Math.floor(maxBars) : maxBars;
  const dates = history.map(point => new Date(point.date));
  // A malformed or unordered date cannot safely be assigned to a calendar bucket.
  if (!dates.length || (typeof limit === "number" && !(limit > 0)) || dates.some((date, i) => !Number.isFinite(date.getTime())
    || date.toISOString().slice(0, 10) !== history[i].date || (i > 0 && date <= dates[i - 1]))) {
    return { bars, interval: "Daily", slotDates: [] };
  }
  const { interval, slots, slot } = grouping(dates, limit);
  // Label the time axis even when a close has no matching open, high or low.
  const slotDates = new Array<string | undefined>(slots);
  let previous = -1;
  let current: Candle | undefined;
  for (const [i, point] of history.entries()) {
    const index = slot(dates[i], i);
    slotDates[index] = point.date;
    if (index !== previous && current) bars.push(current);
    if (!hasPrices(point)) {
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
