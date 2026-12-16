import type { Observation } from "../lib/market";
import { hasSessionGap } from "./equitySessions";

const dayMs = 86_400_000;

// Seed with the first N trading closes. Weekends and exchange holidays do not
// add observations. After a data outage, warm up again with fresh closes.
export function exponentialMovingAverage(points: Observation[], days: number): (number | null)[] {
  const weight = 2 / (days + 1);
  let size = 0, sum = 0, average = 0;
  let previous = -Infinity;
  return points.map(({date, value}) => {
    const time = Date.parse(date);
    if (!Number.isFinite(time) || time <= previous || !Number.isFinite(value) || value <= 0) {
      size = sum = 0;
      return null;
    }
    if (hasSessionGap(previous, time)) size = sum = 0;
    previous = time;
    if (size < days) {
      sum += value;
      size++;
      if (size < days) return null;
      average = sum / days;
    } else {
      average += weight * (value - average);
    }
    return average;
  });
}

// UTC block dates from https://bitcoin.org/en/halving. No projected events.
export const halvings = ["2012-11-28", "2016-07-09", "2020-05-11", "2024-04-20"];

export function halvingCycle(date: string) {
  const start = halvings.filter(day => day <= date).at(-1);
  if (!start) return null;
  const days = (Date.parse(date) - Date.parse(start)) / dayMs;
  if (!Number.isInteger(days)) return null;
  const elapsed = Number(date.slice(0, 4)) - Number(start.slice(0, 4));
  const year = elapsed + Number(date.slice(5) >= start.slice(5));
  return { start, year, days };
}

// Use consecutive UTC days, including the selected day's close. A missing day
// must leave a break until another full window has formed.
export function simpleMovingAverage(points: Observation[], days: number): (number | null)[] {
  let sum = 0;
  let size = 0;
  let last = NaN;
  return points.map(({date, value}, i) => {
    const time = Date.parse(date);
    if (time - last !== dayMs) size = sum = 0;
    last = time;
    if (!Number.isFinite(time) || !Number.isFinite(value) || value <= 0) {
      size = sum = 0;
      return null;
    }
    sum += value;
    if (size === days) sum -= points[i - days].value;
    else size++;
    return size === days ? sum / days : null;
  });
}
