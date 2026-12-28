import {act, renderHook, waitFor} from "@testing-library/react";
import {expect, it, vi} from "vitest";
import {ctaSeries} from "../charts/cta";
import {intradaySeries, useIntraday, withSession} from "../features/market/useIntraday";
import {scanPatterns} from "../features/technicals/patterns";
import type {Indicator, Observation} from "../lib/market";
import {useHistory} from "../lib/useHistory";
import {bars} from "./technicals/bars";

function series(id: string, history: Observation[]): Indicator {
  const last = history.at(-1)!;
  return {
    id, label: id, history, unit: "index", as_of: last.date, value: last.value,
    change: null, change_pct: null, source: "fixture", source_url: "https://example.com", note: null,
  };
}

it("uses the exact requested VIX baseline even when a holiday has its own observation", () => {
  const history = [
    {date: "2026-11-25", value: 28.29}, {date: "2026-11-26", value: 26.80},
    {date: "2026-11-27", value: 23.76},
  ];
  const bar = {date: "2026-11-27T17:55:00Z", open: 24, high: 25, low: 23, value: 23.76};
  const feed = {
    session: "2026-11-27", previous_session: "2026-11-25", configured: true, bars: {vix: [bar]},
    sectors: {}, sector_as_of: null, warning: null,
  };
  const changes = [history.slice(0, 2), history].map(rows => {
    const daily = series("vix", rows);
    return withSession(daily, intradaySeries(feed, daily)!).change;
  });
  expect(changes[0]).toBeCloseTo(-4.53);
  expect(changes[1]).toBeCloseTo(-4.53);
});

const session = {configured: true, source: "Yahoo Finance", session: "2026-12-23"};
const candle = {date: "2026-12-23T20:55:00Z", open: 100, high: 107, low: 97, value: 101};
const earlier = {...candle, date: "2026-12-23T20:50:00Z", high: 102, low: 99};
const print = {
  date: "2026-12-23T21:00:00Z", open: 101, high: 101, low: 101, value: 101, closing_print: true,
};

it("allows a real final five-minute candle to replace a lone closing print", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({...session, bars: {spy: [earlier, print]}}))
    .mockResolvedValueOnce(Response.json({...session, bars: {spy: [earlier, candle]}})));
  const {result, rerender} = renderHook(n => useIntraday(true, n), {initialProps: 1});
  await act(async () => {});
  expect(result.current.feed?.bars.spy?.at(-1)?.closing_print).toBe(true);
  rerender(2);
  await act(async () => {});
  expect(result.current.feed?.bars.spy?.at(-1)).toMatchObject({high: 107, low: 97, value: 101});
});

it("expires an old provisional sector batch after a completed refresh with no sectors", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-23T20:58:00Z"));
  const tickers = "XLC XLY XLP XLE XLF XLV XLI XLB XLRE XLK XLU".split(" ");
  const sectors = Object.fromEntries(tickers.map(t => [t, t === "XLC" ? -5 : 1]));
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({...session, sectors, sector_as_of: "2026-12-23T20:57:00Z"}))
    .mockResolvedValueOnce(Response.json({...session, sectors: {}, sector_as_of: null,
      warning: "Intraday sector prices unavailable."})));
  const {result, rerender} = renderHook(n => useIntraday(true, n), {initialProps: 1});
  await act(async () => {});
  expect(result.current.feed?.sectors.XLC).toBe(-5);
  vi.setSystemTime(new Date("2026-12-23T21:20:00Z"));
  rerender(2);
  await act(async () => {});
  expect(result.current.feed?.sector_as_of).toBeNull();
});

it("counts a pole exactly at the inclusive 7 percent threshold", () => {
  const history = bars([100, 102, 104, 106, 107, 106, 105.5, 105.5, 105.5, 110]);
  expect(scanPatterns(history)).toContainEqual(expect.objectContaining({kind: "Bull flag", status: "Breakout"}));
});

it("scores an exact tie of the 20 and 120 session averages as neutral", () => {
  const prices = [...Array(133).fill(100), ...Array(100).fill(100.01),
    ...Array(10).fill(100), ...Array(10).fill(100.02)];
  const history = prices.map((value, i) => ({
    date: new Date(Date.UTC(2024, 0, 1 + i + 2 * Math.floor(i / 5))).toISOString().slice(0, 10), value,
  }));
  const point = ctaSeries(series("spx", history))!.history.at(-1)!;
  expect.soft(point.crossover).toBeCloseTo(0, 10);
  expect(point.value).toBeCloseTo(38.1711, 3);
});

it("reloads a supplemental put/call chart when only the preview date and value advance", async () => {
  const snapshot = "2026-12-23T23:10:00Z";
  const old = {...series("put_call", [{date: "2026-12-23", value: 0.77}]), unit: "ratio" as const};
  const next = {...series("put_call", [...old.history, {date: "2026-12-24", value: 1.01}]), unit: "ratio" as const};
  const response = (data: Indicator) => Response.json(data, {headers: {"X-Market-Snapshot": snapshot}});
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response(old)).mockResolvedValueOnce(response(next)));
  const {result, rerender} = renderHook(
    revision => useHistory("put_call", snapshot, revision, revision ? next : old), {initialProps: 0},
  );
  await waitFor(() => expect(result.current.entry?.series.value).toBe(0.77));
  rerender(1);
  await waitFor(() => expect(result.current.entry?.series.value).toBe(1.01));
});
