import { expect, it } from "vitest";
import { groupCandles } from "../../charts/candles";

const session = (date: string, open = 100, high = 102, low = 99, value = 101) =>
  ({ date, open, high, low, value });

it("uses one slot per visible session and never fills in close-only data", () => {
  const first = session("2025-01-03", 102, 102, 102, 102);
  const last = session("2025-01-07");
  expect(groupCandles([first, { date: "2025-01-06", value: 100 }, last], 3)).toEqual({
    interval: "Daily", slotDates: [first.date, "2025-01-06", last.date], bars: [
      { ...first, slot: 0, startDate: first.date },
      { ...last, slot: 2, startDate: last.date },
    ],
  });
  expect(groupCandles([{ date: "2025-01-06", value: 100 }], 10).bars).toEqual([]);
});

it("starts weeks on Monday UTC, including partial weeks across a year boundary", () => {
  const sessions = [
    session("2024-12-31", 100, 104, 98, 101),
    session("2025-01-02", 101, 112, 92, 102),
    session("2025-01-03", 103, 105, 97, 98),
    session("2025-01-06"),
  ];
  const original = sessions.map(point => ({ ...point }));
  expect(groupCandles(sessions, 2)).toEqual({
    interval: "Weekly", slotDates: ["2025-01-03", "2025-01-06"], bars: [
      { slot: 0, startDate: "2024-12-31", date: "2025-01-03", open: 100, high: 112, low: 92, value: 98 },
      { slot: 1, startDate: "2025-01-06", ...sessions[3] },
    ],
  });
  expect(sessions).toEqual(original);
});

it.each([0, 1, 2])("drops a whole week with a missing price at offset %i, preserving other slots", offset => {
  const history = ["2025-05-02", "2025-05-05", "2025-05-06", "2025-05-07", "2025-05-12"]
    .map((date, i) => i === offset + 1 ? { date, value: 100 } : session(date));
  const { bars, slotDates, interval } = groupCandles(history, 3);
  expect(interval).toBe("Weekly");
  expect(slotDates).toEqual(["2025-05-02", "2025-05-07", "2025-05-12"]);
  expect(bars.map(bar => bar.slot)).toEqual([0, 2]);
});

it("rejects invalid OHLC values and impossible ranges", () => {
  const bad = [{ high: Infinity }, { low: NaN }, { open: 0 }, { value: NaN }, { low: -1 },
    { open: 103 }, { open: 98 }, { value: 98 }, { value: 103 }, { low: 103 }];
  const history = bad.map((changes, i) => ({ ...session("2025-03-" + (10 + i)), ...changes }));
  const { slotDates, bars } = groupCandles(history, 20);
  expect(slotDates).toHaveLength(bad.length);
  expect(bars).toEqual([]);
});

it("leaves room for entirely absent calendar periods", () => {
  const history = ["2024-01-03", "2024-01-31", "2024-03-01", "2024-03-29"].map(date => session(date));
  const { bars, slotDates, interval } = groupCandles(history, 3);
  expect(interval).toBe("Monthly");
  expect(slotDates).toEqual(["2024-01-31", undefined, "2024-03-29"]);
  expect(bars.map(bar => bar.slot)).toEqual([0, 2]);
});

it("uses fixed pairs of Monday weeks when single weeks would overfill the chart", () => {
  const history = ["2024-01-08", "2024-01-16", "2024-01-22", "2024-01-29"].map(date => session(date));
  const { bars, interval } = groupCandles(history, 2);
  expect(interval).toBe("2 weeks");
  expect(bars.map(bar => [bar.startDate, bar.date])).toEqual([
    ["2024-01-08", "2024-01-16"], ["2024-01-22", "2024-01-29"],
  ]);
});

it.each([
  [24, "Monthly", 24, "2024-01-24"],
  [12, "Quarterly", 8, "2024-03-24"],
  [4, "6 months", 4, "2024-06-24"],
  [2, "Yearly", 2, "2024-12-24"],
  [1, "2 years", 1, "2025-12-24"],
] as const)("chooses the finest calendar interval fitting %i slots", (limit, interval, slots, end) => {
  const history = Array.from({length: 24}, (_, i) =>
    [8, 24].map(day => session(new Date(Date.UTC(2024, i, day)).toISOString().slice(0, 10)))).flat();
  const result = groupCandles(history, limit);
  expect(result.interval).toBe(interval);
  expect(result.slotDates).toHaveLength(slots);
  expect(result.bars).toHaveLength(slots);
  expect(result.bars[0]).toMatchObject({ startDate: "2024-01-08", date: end });
});

it("has no candles to display for an empty viewport or a date that cannot be grouped", () => {
  expect(groupCandles([], 10)).toEqual({ interval: "Daily", slotDates: [], bars: [] });
  expect(groupCandles([session("2025-01-03")], 0).bars).toEqual([]);
  expect(groupCandles([session("2025-02-30")], 10).bars).toEqual([]);
});
