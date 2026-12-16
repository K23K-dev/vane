// UTC trading dates. A leap-day anniversary falls on February 28 in a shorter year.
export function anniversary(start: number, years: number) {
  const date = new Date(start);
  const day = date.getUTCDate();
  date.setUTCFullYear(date.getUTCFullYear() + years);
  if (date.getUTCDate() !== day) date.setUTCDate(0);
  return date.getTime();
}

/** Compound a growth factor (1.1 for a 10% gain) over actual calendar years. */
export function cagrPct(growth: number, start: number, end: number) {
  let years = new Date(end).getUTCFullYear() - new Date(start).getUTCFullYear();
  if (anniversary(start, years) > end) years--;
  if (years < 1) return null;
  const last = anniversary(start, years);
  const elapsed = years + (end - last) / (anniversary(start, years + 1) - last);
  return 100 * (growth ** (1 / elapsed) - 1);
}
