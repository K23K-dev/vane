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
    let sum = points[start].value;
    let end = start + 1;
    while (end < points.length && period(points[end].date) === key) {
      sum += points[end].value;
      end++;
    }
    averages.push({startDate, date: points[end - 1].date, value: sum / (end - start)});
    start = end;
  }
  return averages;
}
