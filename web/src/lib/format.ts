const eastern = "America/New_York";
const easternDay = new Intl.DateTimeFormat("en-CA", {
  year: "numeric", month: "2-digit", day: "2-digit", timeZone: eastern,
});
const easternClock = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", timeZone: eastern,
});
export const shortDate = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
export const shortMonth = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
export const yearOnly = new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone: "UTC" });
const fullDate = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const dateTime = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const wholeDollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
export const compactDollars = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2,
});

export const todayEastern = (now = new Date()) => easternDay.format(now);
export const timeEastern = (now: Date) => easternClock.format(now);
export const isoDay = (timestamp = Date.now()) => new Date(timestamp).toISOString().slice(0, 10);

// Use consecutive, zero-based months so gaps and year boundaries stay explicit.
export function monthIndex(date: string) {
  return Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7)) - 1;
}

export function validDate(date: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return false;
  const stamp = Date.parse(date);
  return Number.isFinite(stamp) && isoDay(stamp) === date;
}

export function money(value?: number | null, digits: 0 | 2 = 2) {
  if (value == null || !Number.isFinite(value)) return "—";
  return (digits === 0 ? wholeDollars : dollars).format(value);
}

export function signedPct(value: number | null | undefined) {
  if (value == null) return "—";
  return (value > 0 ? "+" : "") + value.toFixed(2) + "%";
}

export function signed(n: number) {
  const cents = Math.round(Math.abs(n) * 100);
  return (cents === 0 ? "" : n > 0 ? "+" : "−") + money(cents / 100, cents % 100 ? 2 : 0);
}

export function formatDate(value: string | null | undefined, currentDay?: string): string {
  if (!value) return "—";
  const date = new Date(`${value.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(date.valueOf())) return value;
  const sameYear = currentDay?.slice(0, 4) === value.slice(0, 4);
  return (sameYear ? shortDate : fullDate).format(date);
}

export function formatDateTime(value: string | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf()) || !/[T ]/.test(value)) return formatDate(value);
  return dateTime.format(date);
}
