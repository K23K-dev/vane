import { expect, it } from "vitest";
import { ctaSeries } from "../../charts/cta";
import type { Indicator } from "../../lib/market";

function spx(prices: number[], year = 2024): Indicator {
  const history = prices.map((value, i) => ({
    date: new Date(Date.UTC(year, 0, i + 1)).toISOString().slice(0, 10),
    value, open: value, low: value, high: value,
  }));
  return {
    id: "spx", unit: "index", label: "S&P 500", history,
    value: prices.at(-1)!, as_of: history.at(-1)!.date, change: 2, change_pct: 1,
    source: "Example", source_url: "https://example.com", note: null,
  };
}

it("scores flat and one-way trends without leverage or a division by zero", () => {
  const prices = Array(253).fill(100);
  expect(ctaSeries(spx(prices))).toMatchObject({value: 0, change: null, change_pct: null});
  for (const direction of [1, -1]) {
    const series = ctaSeries(spx(prices.map((_, i) => 100 * Math.exp(i * direction * .001))))!;
    expect(series.value).toBe(direction * 100);
    expect(series.history[0]).not.toHaveProperty("open");
    expect(series.history[0].volatility).toBeCloseTo(.1 * Math.sqrt(252));
  }
});

it("clips horizons individually, reports simple returns and scales down at high volatility", () => {
  const prices = Array(253).fill(100);
  prices[0] *= Math.exp(-.03);
  prices[189] *= Math.exp(.002);
  prices[191] *= Math.exp(.01);
  const point = ctaSeries(spx(prices))!.history[0];
  const daily = Math.sqrt((2 * .01 ** 2 + .002 ** 2) / 63);
  // The clipped 12M signal and negative crossover cancel each other.
  expect(point.crossover).toBe(-1);
  expect(point.value).toBeCloseTo(-.002 / (daily * Math.sqrt(63)) * 25, 8);
  expect(point.fast).toBeCloseTo(Math.expm1(-.002) * 100);
  expect(point.medium).toBe(0);
  expect(point.slow).toBeCloseTo(Math.expm1(.03) * 100);
  expect(point.close).toBe(100);
  const volatile = ctaSeries(spx(prices.map((_, i) => 100 * Math.exp(i * .03))))!;
  expect(volatile.value).toBeCloseTo(100 * .15 / (.03 * Math.sqrt(252)));
});

it("starts in 2000 with a full lookback and omits histories ending before 2000", () => {
  const prices = Array.from({length: 366}, (_, i) => 100 + i);
  expect(ctaSeries(spx(prices.slice(0, 365), 1999))).toBeUndefined();
  const series = ctaSeries(spx(prices, 1999))!;
  expect(series.history).toHaveLength(1);
  expect(series.history[0]).toMatchObject({date: "2000-01-01", close: 465, crossover: 1});
  expect(series.history[0].slow).toBeCloseTo((465 / 213 - 1) * 100);
  expect(series.change).toBeNull();
});

it("matches the 28-point preview exactly and keeps future closes out of earlier scores", () => {
  const prices = Array.from({length: 318}, (_, i) => 100 + i / 20 + Math.sin(i / 5));
  const input = spx(prices);
  const full = ctaSeries(input)!;
  const preview = ctaSeries({...input, history: input.history.slice(-280)})!;
  expect(preview.history).toHaveLength(28);
  expect(preview.history).toEqual(full.history.slice(-28));
  expect(preview.change).toBe(full.value - full.history.at(-2)!.value);
  expect(ctaSeries(spx(prices.slice(0, 300)))!.history).toEqual(full.history.slice(0, 48));
});

it("gives 3/6/12-month momentum and the 20/120 crossover equal weight, including ties", () => {
  const prices = Array(253).fill(100.01);
  expect(ctaSeries(spx(prices.slice(1)))).toBeUndefined();
  expect(ctaSeries(spx(prices))!.history[0]).toMatchObject({value: 0, crossover: 0});
  prices[0] = 80; // Only the 12-month return contributes.
  expect(ctaSeries(spx(prices))!.value).toBe(25);
  prices[133] = 110; // Oldest close inside the 120-session average.
  expect(ctaSeries(spx(prices))!.history[0]).toMatchObject({value: 0, crossover: -1});
  prices[133] = 100.01;
  prices[233] = 100.02; // Oldest close inside the 20-session average.
  expect(ctaSeries(spx(prices))!.history[0]).toMatchObject({value: 50, crossover: 1});
});

it("scales the whole blend once and uses only the trailing 253 closes", () => {
  const prices = Array.from({length: 310}, (_, i) => 5000 * Math.exp(-.02 * i));
  const input = spx(prices);
  const series = ctaSeries(input)!;
  expect(series.value).toBeCloseTo(-100 * .15 / (.02 * Math.sqrt(252)));
  const lastWindow = ctaSeries({...input, history: input.history.slice(-253)})!;
  expect(lastWindow.history[0]).toEqual(series.history.at(-1));
  const prefix = ctaSeries(spx(prices.slice(0, 270)))!;
  expect(series.history.slice(0, 18)).toEqual(prefix.history);
});

it("withholds CTA after a long gap until there are 253 new closes", () => {
  const input = spx(Array(600).fill(100));
  const history = input.history;
  expect(ctaSeries({...input, history: [...history.slice(0, 280), ...history.slice(-252)]})).toBeUndefined();
  const recovered = ctaSeries({...input, history: [...history.slice(0, 280), ...history.slice(-253)]});
  expect(recovered?.history).toHaveLength(1);
  expect(recovered?.change).toBeNull();
  // A single holiday week between valid sessions is within the gap allowance.
  expect(ctaSeries({...input, history: [...history.slice(0, 530), ...history.slice(536)]})).toBeDefined();
});

it("rejects sparse observations even when none of the gaps exceeds a week", () => {
  const input = spx(Array(600).fill(100));
  const history = input.history.filter((_, i) => i % 2 === 1);
  expect(ctaSeries({...input, history})).toBeUndefined();
});

it("withholds invalid, incomplete and inconsistent SPX inputs", () => {
  const prices = Array(253).fill(100);
  const valid = spx(prices);
  expect(ctaSeries(spx(prices.slice(1)))).toBeUndefined();
  expect(ctaSeries({...valid, id: "vix"})).toBeUndefined();
  expect(ctaSeries({...valid, value: 101})).toBeUndefined();
  expect(ctaSeries({...valid, as_of: valid.history[0].date})).toBeUndefined();
  for (const value of [0, -1, Infinity, NaN]) {
    expect(ctaSeries(spx(prices.map((p, i) => i === 64 ? value : p)))).toBeUndefined();
  }
  for (const date of ["2024-02-31", valid.history[10].date, valid.history[9].date]) {
    const invalid = spx(prices);
    invalid.history[11].date = date;
    expect(ctaSeries(invalid)).toBeUndefined();
  }
});
