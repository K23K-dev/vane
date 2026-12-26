import type { Observation } from "../lib/market";
import { week } from "./candles";

type Interval = "weekly" | "monthly";
type Average = Observation & { startDate: string };

export function putCallInterval(months: number | null, ranges: ReadonlyMap<number, number>): Interval | null {
  // A short archive can also open on All. Keep daily detail for a year or less.
  if (months === null) return ranges.has(60) ? "monthly" : ranges.has(12) ? "weekly" : null;
  return months > 60 ? "monthly" : months > 12 ? "weekly" : null;
}

// Each reported session in the visible range gets equal weight, including partial periods.
export function putCallAverages(points: Observation[], interval: Interval): Average[] {
  const averages: Average[] = [];
  const period = (date: string) => interval === "weekly" ? week(new Date(date)) : date.slice(0, 7);
  for (let start = 0; start < points.length;) {
    const startDate = points[start].date;
    const key = period(startDate);
    // Cboe reports hundredths. Sum integers so rounding ties survive until display.
    let hundredths = Math.round(points[start].value * 100);
    let end = start + 1;
    while (end < points.length && period(points[end].date) === key) {
      hundredths += Math.round(points[end].value * 100);
      end++;
    }
    averages.push({startDate, date: points[end - 1].date, value: hundredths / (100 * (end - start))});
    start = end;
  }
  return averages;
}
