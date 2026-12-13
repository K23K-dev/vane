const week = 7 * 86_400_000;
const lastBeforeBankHoliday = Date.parse("1933-03-03");
const reopening = Date.parse("1933-03-15");

// These were consecutive NYSE closes. Keep rejecting unexplained gaps over a week.
export function hasSessionGap(previous: number, next: number) {
  return next - previous > week && !(previous === lastBeforeBankHoliday && next === reopening);
}

// Extraordinary weekday closures during the 1933 bank holiday and the 1968
// paperwork crisis. Reduce the coverage requirement without inserting prices.
const closures = [
  "1933-03-06", "1933-03-07", "1933-03-08", "1933-03-09", "1933-03-10", "1933-03-13", "1933-03-14",
  "1968-06-12", "1968-06-19", "1968-06-26", "1968-07-10", "1968-07-17", "1968-07-24", "1968-07-31",
  "1968-08-07", "1968-08-14", "1968-08-21", "1968-08-28", "1968-09-11", "1968-09-18", "1968-09-25",
  "1968-10-02", "1968-10-09", "1968-10-16", "1968-10-23", "1968-10-30", "1968-11-20", "1968-12-04",
  "1968-12-11", "1968-12-18",
].map(Date.parse);

export function hasSessionCoverage(count: number, minimum: number, from: number, through: number) {
  if (count >= minimum) return true;
  return count + closures.filter(day => day > from && day <= through).length >= minimum;
}
