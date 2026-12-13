export function priceTicks(min: number, max: number) {
  if (min > max) return [];
  if (min === max) return [min];
  const target = Math.max(.01, (max - min) / 5);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 2.5, 5, 10].map(n => n * magnitude).find(n => n >= target) ?? target;
  const first = Math.ceil(min / step);
  const last = Math.floor(max / step);
  return Array.from({length: last - first + 1}, (_, i) => (first + i) * step);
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
  if (dx >= 3 * 365 * dayMs) {
    const first = new Date(x0).getUTCFullYear();
    const span = new Date(end).getUTCFullYear() - first;
    const count = span === 10 ? 5 : Math.min(6, span);
    return Array.from({length: count + 1}, (_, i) => ({
      label: String(first + Math.round(i * span / count)), left: 100 * i / count,
    }));
  }
  const short = dx < 6 * 31 * dayMs;
  const format = new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: short ? "numeric" : undefined, year: short ? undefined : "numeric", timeZone: "UTC",
  });
  const count = Math.max(1, Math.min(6, Math.floor(dx / dayMs)));
  return Array.from({length: count + 1}, (_, i) => ({ label: format.format(x0 + i * dx / count), left: 100 * i / count }));
}
