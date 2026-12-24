import { isoDay } from "./format";

// Preserve the UTC trading day, clamped to the end of a shorter month.
export function shiftMonths(start: string | number, months: number) {
  const date = new Date(start);
  const day = date.getUTCDate();
  date.setUTCMonth(date.getUTCMonth() + months);
  if (date.getUTCDate() !== day) date.setUTCDate(0);
  return date.getTime();
}

export const anniversary = (start: number, years: number) => shiftMonths(start, 12 * years);
export const yearsBefore = (end: string, years: number) => isoDay(shiftMonths(end, -12 * years));

/** Compound a growth factor (1.1 for a 10% gain) over actual calendar years. */
export function cagrPct(growth: number, start: number, end: number) {
  let years = new Date(end).getUTCFullYear() - new Date(start).getUTCFullYear();
  if (anniversary(start, years) > end) years--;
  if (years < 1) return null;
  const last = anniversary(start, years);
  const elapsed = years + (end - last) / (anniversary(start, years + 1) - last);
  return 100 * (growth ** (1 / elapsed) - 1);
}
