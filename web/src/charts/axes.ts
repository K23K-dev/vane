import { shortDate, shortMonth, yearOnly } from "../lib/format";

export function priceScale(min: number, max: number, intervals = 5) {
  if (min >= max) return { step: 0, ticks: min === max ? [min] : [] };
  const target = Math.max(.01, (max - min) / intervals);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 2.5, 5, 10].map(n => n * magnitude).find(n => n >= target) ?? target;
  const first = Math.ceil(min / step);
  const last = Math.floor(max / step);
  return { step, ticks: Array.from({length: last - first + 1}, (_, i) => (first + i) * step) };
}

export function priceTicks(min: number, max: number) {
  return priceScale(min, max).ticks;
}

export function logPriceTicks(min: number, max: number) {
  const steps = max / min > 200 ? [1, 3] : [1, 2, 5];
  const ticks: number[] = [];
  for (let power = Math.floor(Math.log10(min)); power <= Math.floor(Math.log10(max)); power++) {
    for (const step of steps) {
      const price = step * 10 ** power;
      if (price >= min && price <= max) ticks.push(price);
    }
  }
  return ticks;
}

const dayMs = 86_400_000;

export function dateTicks(x0: number, end: number) {
  if (end <= x0) return [];
  const dx = end - x0;
  const ticks = (count: number, format: Intl.DateTimeFormat) =>
    Array.from({length: count + 1}, (_, i) => ({ label: format.format(x0 + i * dx / count), left: 100 * i / count }));
  if (dx >= 3 * 365 * dayMs) {
    const first = new Date(x0).getUTCFullYear();
    const span = new Date(end).getUTCFullYear() - first;
    const count = span === 10 ? 5 : Math.min(6, span);
    const years = ticks(count, yearOnly);
    // Leap days can put two evenly spaced ticks in the same year.
    return years.some((tick, i) => tick.label === years[i - 1]?.label) ? ticks(count - 1, yearOnly) : years;
  }
  const format = dx < 6 * 31 * dayMs ? shortDate : shortMonth;
  const count = Math.max(1, Math.min(6, Math.floor(dx / dayMs)));
  return ticks(count, format);
}

export function timeAxis(start:number, end:number) {
  const first = new Date(start).getUTCFullYear();
  const last = new Date(end).getUTCFullYear();
  const span = last - first;
  if (span < 10) return dateTicks(start, end);
  const step = span > 40 ? 10 : span > 16 ? 5 : 2;
  // Keep the true coverage visible even when the first round year is several years in.
  const dates = [{label:String(first), left:0}];
  for (let year = Math.ceil(first / step) * step; year < last; year += step) {
    const left = 100 * (Date.UTC(year, 0, 1) - start) / (end - start);
    if (left >= 9 && left <= 91) dates.push({label:String(year),left});
  }
  dates.push({label:String(last), left:100});
  return dates;
}

export function priceAxis(low:number, high:number) {
  if (high / low < 4) return priceTicks(low, high);
  if (high / low > 64) return logPriceTicks(low, high);
  const ticks = [];
  for (let tick = 100 * 2 ** Math.ceil(Math.log2(low / 100)); tick <= high * 1.045; tick *= 2) {
    ticks.push(tick);
  }
  return ticks;
}

// Charts use sorted timestamps or already projected x coordinates. Search the
// original samples so even sessions that share a pixel remain selectable.
type AxisPoint = number | {date: string};
const valueOf = (point: AxisPoint) => typeof point === "number" ? point : Date.parse(point.date);

export function firstAtOrAfter(points: AxisPoint[], target: number) {
  let lo = 0;
  let hi = points.length;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (valueOf(points[mid]) < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function nearest(points: AxisPoint[], target: number) {
  const next = Math.min(firstAtOrAfter(points, target), points.length - 1);
  if (next <= 0) return 0;
  return target - valueOf(points[next - 1]) < valueOf(points[next]) - target ? next - 1 : next;
}
