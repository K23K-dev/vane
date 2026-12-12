import { expect, it } from "vitest";
import { drawdownHistory } from "./drawdown";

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
