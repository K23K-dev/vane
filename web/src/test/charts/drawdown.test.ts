import { expect, it } from "vitest";
import { drawdownHistory, drawdownSeries } from "../../charts/drawdown";
import type { Indicator, Observation } from "../../lib/market";

const date = (day: number) => new Date(Date.UTC(2024, 0, 1 + day)).toISOString().slice(0, 10);

it("keeps the closing record across years and gaps until an equal or higher close", () => {
  const history = [[0, 120], [1, 90], [364, 100], [730, 90], [731, 120], [732, 90], [733, 150]]
    .map(([day, value]) => ({date: date(day), value, high: 200}));
  const points = drawdownHistory(history);
  expect(points[0]).toMatchObject({peak: 120, value: 0});
  expect(points[3]).toEqual({date: date(730), close: 90, peak: 120, peakDate: date(0), value: -25});
  expect(points[5]).toMatchObject({peak: 120, peakDate: date(731), value: -25});
  expect(points[6]).toMatchObject({peak: 150, peakDate: date(733), value: 0});
});

it("reproduces the full chart from a preview without using later highs", () => {
  const history = [120, 100, 90, 125, 100].map((value, i) => ({date: date(i), value}));
  const preview = history.slice(2);
  const seeded = drawdownHistory(preview, {priorHigh: history[0]});
  expect(seeded).toEqual(drawdownHistory(history).slice(2));
  expect(seeded.map(p => p.value)).toEqual([-25, 0, -20]);
  expect(drawdownHistory(preview, {priorHigh: history[3]})).toEqual([]);
  expect(drawdownHistory(preview, {priorHigh: {date: date(0), value: 0}})).toEqual([]);
});

it("skips invalid closes and malformed, duplicate or out-of-order dates", () => {
  const points = drawdownHistory([
    {date: date(1), value: 100}, {date: "2024-02-31", value: 200}, {date: "invalid", value: 200},
    {date: date(1), value: 200}, {date: date(0), value: 200},
    ...[NaN, Infinity, 0, -1].map((value, i) => ({date: date(2 + i), value})),
    {date: date(7), value: 90},
  ]);
  expect(points).toHaveLength(2);
  expect(points[1]).toEqual({date: date(7), close: 90, peakDate: date(1), peak: 100, value: -10});
});

function bitcoin(history: Observation[]): Indicator {
  const latest = history.at(-1)!;
  return {
    id: "btc", label: "Bitcoin", unit: "usd", history, as_of: latest.date, value: latest.value,
    source: "Kraken", source_url: "https://www.kraken.com", note: null, change: 5, change_pct: 2,
  };
}

it("allows SPX index closes for overview dip signals and excludes volatility indices", () => {
  const series = {...bitcoin([{date: date(0), value: 90}]), id: "spx", unit: "index" as const};
  const priorHigh = {date: "2021-12-01", value: 120};
  expect(drawdownSeries(series, priorHigh)?.history.at(-1)).toMatchObject({peak:120, close:90, value:-25});
  expect(drawdownSeries({...series, id:"vix"})).toBeUndefined();
});

const candles = Array.from({length: 729}, (_, day) => ({
  date: new Date(Date.UTC(2014, 8, 17 + day)).toISOString().slice(0, 10),
  value: 90, high: day === 0 ? 120 : day >= 727 ? 180 : 90,
}));

it("keeps the BTC intraday record across years without looking ahead", () => {
  const result = drawdownSeries(bitcoin(candles));
  expect(result).toMatchObject({id: "btc_drawdown", value: -50, change: null, change_pct: null});
  expect(result?.history[726]).toMatchObject({peak: 120, peakDate: "2014-09-17", value: -25});
  expect(result?.history[728]).toMatchObject({peak: 180, peakDate: candles[728].date});
});

it("withholds the BTC drawdown for incomplete archives, missing highs or mismatched prices", () => {
  expect(drawdownSeries(bitcoin(candles.slice(1)))).toBeUndefined();
  expect(drawdownSeries(bitcoin(candles.filter((_, i) => i !== 15)))).toBeUndefined();
  for (const high of [NaN, Infinity, 89, undefined]) {
    const series = bitcoin(candles.map((p, i) => i === 15 ? { ...p, high } : p));
    expect(drawdownSeries(series)).toBeUndefined();
  }
  expect(drawdownSeries({ ...bitcoin(candles), value: null })).toBeUndefined();
  expect(drawdownSeries({ ...bitcoin(candles), value: 101 })).toBeUndefined();
});
