import { expect, it } from "vitest";
import { bitcoinAllTime, drawdownHistory, drawdownSeries } from "../../charts/drawdown";
import type { Indicator, Observation } from "../../lib/market";

// Jan 1, 2024 was a Monday. Offsets deliberately span leap day and DST changes.
const date = (day: number) => new Date(Date.UTC(2024, 0, 1 + day)).toISOString().slice(0, 10);
const prices = (through: number) => Array.from({ length: through + 1 }, (_, day) => ({ date: date(day), value: 90 }));

it("drops a closing high exactly 52 weeks later and finds the next highest remaining close", () => {
  const history = prices(365);
  history[0].value = 120;
  history[1].value = 100;
  const points = drawdownHistory(history.filter((_, day) => day % 7 < 5));
  expect(points.slice(-3)).toEqual([
    { date: date(361), close: 90, peak: 120, peakDate: date(0), value: -25 },
    { date: date(364), close: 90, peak: 100, peakDate: date(1), value: -10 },
    { date: date(365), close: 90, peak: 90, peakDate: date(365), value: 0 },
  ]);
});

it("includes today's close, prefers the latest equal high and never looks ahead", () => {
  const history = prices(367);
  history[40].value = history[365].value = 100;
  history[367].value = 105;
  const earlier = drawdownHistory(history.slice(0, 365));
  const points = drawdownHistory(history);
  expect(points.slice(0, -3)).toEqual(earlier);
  expect(earlier.at(-1)?.peakDate).toBe(date(40));
  expect(points.slice(-3)).toEqual([
    { date: date(365), close: 100, peak: 100, peakDate: date(365), value: 0 },
    { date: date(366), close: 90, peak: 100, peakDate: date(365), value: -10 },
    { date: date(367), close: 105, peak: 105, peakDate: date(367), value: 0 },
  ]);
});

it("requires near-full daily coverage and allows a holiday weekend at the start", () => {
  expect(drawdownHistory([])).toEqual([]);
  expect(drawdownHistory(prices(359))).toEqual([]);
  expect(drawdownHistory(prices(360))).toHaveLength(1);
  const sessions = prices(364).filter((_, day) => day > 0 && day % 7 < 5 && !(day % 7 === 2 && day < 140));
  expect(sessions).toHaveLength(240);
  expect(drawdownHistory(sessions)).toHaveLength(1);
  const sparse = sessions.filter((_, i) => i !== 80);
  expect(drawdownHistory([...sparse, ...sparse])).toEqual([]);
});

it("skips invalid closes and malformed, duplicate or out-of-order dates", () => {
  const history = prices(367);
  history[60] = { date: "2024-02-31", value: 200 };
  history[61] = { date: "invalid", value: 200 };
  history[100].value = 100;
  history[361].value = NaN;
  history[362].value = Infinity;
  history[363].value = 0;
  history[364].value = -1;
  history[365] = { date: date(360), value: 200 };
  history[366] = { date: date(359), value: 200 };
  expect(drawdownHistory(history)).toEqual([360, 367].map(day => ({
    date: date(day), close: 90, peakDate: date(100), peak: 100, value: -10,
  })));
});

it("rebuilds history after a prolonged outage while tolerating shorter gaps", () => {
  const history = prices(740);
  history[365].value = 100;
  const points = drawdownHistory(history.filter((_, day) => day < 370 || day >= 377));
  expect(points.find(point => point.date === date(377))).toBeUndefined();
  expect(points.find(point => point.date > date(369))).toMatchObject({ date: date(737), peak: 90 });
  const shorter = drawdownHistory(history.filter((_, day) => day < 370 || day >= 376));
  expect(shorter.find(point => point.date === date(376))).toMatchObject({ peak: 100, value: -10 });
});

function bitcoin(history: Observation[]): Indicator {
  const latest = history.at(-1)!;
  return {
    id: "btc", label: "Bitcoin", unit: "usd", history, as_of: latest.date, value: latest.value,
    source: "Kraken", source_url: "https://www.kraken.com", note: null, change: 5, change_pct: 2,
  };
}

it("allows SPX index closes for overview dip signals and excludes volatility indices", () => {
  const history = prices(365).filter((_, i) => i % 7 < 5);
  history[20].value = 120;
  const series = {...bitcoin(history), id:"spx", unit:"index" as const};
  expect(drawdownSeries(series)?.history.at(-1)).toMatchObject({peak:120, close:90, value:-25});
  expect(drawdownSeries({...series, id:"vix"})).toBeUndefined();
});

it("uses BTC candle highs on weekends and expires them after exactly 364 UTC days", () => {
  const candles = prices(364).map(point => ({ ...point, high: 100 }));
  candles[0].high = 120;
  expect(drawdownSeries(bitcoin(candles.slice(0, 363)))).toBeUndefined();
  const result = drawdownSeries(bitcoin(candles));
  expect(result).toMatchObject({ id: "btc_drawdown", value: -10, change: null, change_pct: null });
  expect(result?.history).toEqual([
    { date: date(363), close: 90, peak: 120, peakDate: date(0), value: -25 },
    { date: date(364), close: 90, peak: 100, peakDate: date(364), value: -10 },
  ]);
  expect(drawdownSeries({ ...bitcoin(candles), id: "spy" })?.value).toBe(0);
});

it("requires an unbroken year after a missed BTC Sunday or invalid high", () => {
  const candles = prices(730).map(point => ({ ...point, high: 100 }));
  expect(drawdownSeries(bitcoin(candles.filter((_, i) => i !== 370)))).toBeUndefined();
  for (const high of [NaN, Infinity, 89, undefined]) {
    const series = bitcoin(candles.map((p, i) => i === 366 ? { ...p, high } : p));
    expect(drawdownSeries(series)?.history.map(p => p.date)).toEqual([363, 364, 365, 730].map(date));
  }
  expect(drawdownSeries({ ...bitcoin(candles), value: null })).toBeUndefined();
  expect(drawdownSeries({ ...bitcoin(candles), value: 101 })).toBeUndefined();
});

it("keeps past BTC peaks across years without looking ahead or trusting partial archives", () => {
  const candles = prices(728).map((point, day) => ({
    ...point, date: new Date(Date.UTC(2014, 8, 17 + day)).toISOString().slice(0, 10), high: 90,
  }));
  candles[0].high = 120;
  candles[727].high = candles[728].high = 180;
  const result = bitcoinAllTime(bitcoin(candles));
  expect(result).toMatchObject({ id: "btc_ath", label: "BTC drawdown · All time", value: -50 });
  expect(result?.history[726]).toMatchObject({ peak: 120, peakDate: "2014-09-17", value: -25 });
  expect(result?.history[728]).toMatchObject({ peak: 180, peakDate: candles[728].date });
  expect(bitcoinAllTime(bitcoin(candles.slice(1)))).toBeUndefined();
  expect(bitcoinAllTime(bitcoin(candles.filter((_, i) => i !== 15)))).toBeUndefined();
  expect(bitcoinAllTime({ ...bitcoin(candles), id: "qqq" })).toBeUndefined();
});
