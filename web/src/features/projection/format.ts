import { isoDay, money, shortMonth } from "../../lib/format";
import { displayTicker } from "../../lib/ticker";

const compact = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1,
});

export function cash(value: number) {
  const magnitude = Math.abs(value);
  if (magnitude >= 1e15) return (value < 0 ? "−" : "") + "$" + magnitude.toExponential(2);
  if (magnitude >= 1e7) return compact.format(value);
  return money(magnitude < .005 ? 0 : value, magnitude >= .005 && magnitude < 1 ? 2 : 0);
}

export const sign = (value: number) => (value >= .005 ? "+" : "") + cash(value);
export const terse = (value: number) => Math.abs(value) >= 1e15 ? cash(value) : compact.format(value);
export const prettyDate = (day: string) => shortMonth.format(Date.parse(day));
export const asPct = (value: number) => value.toFixed(2) + "%";
export const tick = (symbol: string) => symbol.startsWith("TSP") ? symbol : displayTicker(symbol);

export function datesFrom(today: string, years: number) {
  const [year, month] = today.split("-").map(Number);
  return Array.from({length: years * 12 + 1}, (_, i) =>
    i === 0 ? today : isoDay(Date.UTC(year, month + i, 0)));
}
