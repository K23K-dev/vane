import { expect, it } from "vitest";
import { groupCandles, marketCandleLimit } from "../../charts/candles";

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

it.each([[[6], [1, 2]], [[7], [0, 2]], [[10], [0, 2]], [[6, 7], [2]]])(
  "omits Bitcoin weeks missing UTC days at offsets %j", (missing, expected) => {
    const input = Array.from({length: 21}, (_, i) => session(new Date(Date.UTC(2025, 0, 6 + i)).toISOString().slice(0, 10)));
    const history = input.filter((_, i) => !missing.includes(i));
    const result = groupCandles(history, 3, "bitcoin");
    expect(result.interval).toBe("Weekly");
    expect(result.bars.map(b => b.slot)).toEqual(expected);
  },
);

it("leaves a daily slot for an absent Bitcoin date", () => {
  const history = [session("2025-01-04"), session("2025-01-06")];
  expect(groupCandles(history, 5, "bitcoin").bars.map(b => b.slot)).toEqual([0, 2]);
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

it("pairs calendar months from January only when requested, including partial months at either end", () => {
  const history = [
    session("2023-12-29"), session("2024-01-02", 105, 120, 103, 110),
    session("2024-02-29", 110, 112, 91, 95), session("2024-03-01"),
  ];
  expect(groupCandles(history, 3).interval).toBe("Quarterly");
  const result = groupCandles(history, 3, "stocks");
  expect(result.interval).toBe("2 months");
  expect(result.slotDates).toEqual(["2023-12-29", "2024-02-29", "2024-03-01"]);
  expect(result.bars[1]).toEqual({
    slot: 1, startDate: "2024-01-02", date: "2024-02-29", open: 105, high: 120, low: 91, value: 95,
  });
});

it("bounds the market candle count on very narrow or wide plots", () => {
  expect(marketCandleLimit(180)).toBe(64);
  expect(marketCandleLimit(803)).toBe(267);
  expect(marketCandleLimit(1600)).toBe(360);
});

it.each([
  ["BTC", "2014-09-17", 803, "Monthly", 148],
  ["BTC", "2014-09-17", 510, "Monthly", 148],
  ["BTC", "2014-09-17", 420, "2 months", 74],
  ["BTC", "2025-12-29", 803, "2 days", 184],
  ["BTC", "2025-12-29", 510, "3 days", 122],
  ["BTC", "2026-09-29", 249, "2 days", 47],
  ["SPY", "1993-01-29", 803, "2 months", 204],
  ["QQQ", "1999-03-10", 510, "2 months", 167],
  ["SPY", "2021-12-29", 803, "Weekly", 262],
  ["SPY", "2021-12-29", 510, "2 weeks", 131],
  ["QQQ", "2025-12-29", 803, "Daily", 262],
] as const)("groups %s from %s at %i pixels into %s candles", (symbol, start, width, interval, count) => {
  const history = [];
  const end = "2026-12-29";
  for (let day = Date.parse(start); day <= Date.parse(end); day += 86_400_000) {
    const date = new Date(day);
    if (symbol !== "BTC" && [0, 6].includes(date.getUTCDay())) continue;
    history.push(session(date.toISOString().slice(0, 10)));
  }
  const result = groupCandles(history, marketCandleLimit(width), symbol === "BTC" ? "bitcoin" : "stocks");
  expect(result.interval).toBe(interval);
  expect(result.bars).toHaveLength(count);
  expect(result.bars[0].startDate).toBe(start);
  expect(result.bars.at(-1)?.date).toBe(end);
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
