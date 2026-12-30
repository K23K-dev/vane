import { StrictMode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import * as publicFunds from "../../features/backtest/publicFunds";
import { useReturns } from "../../features/projection/useReturns";
import { TabCacheProvider, useTabCache } from "../../lib/tabCache";

const prices = [
  {date: "2021-11-10", value: 100},
  {date: "2023-11-10", value: 121},
  {date: "2024-11-08", value: 133.1},
  {date: "2024-11-11", value: 200},
  {date: "2025-11-10", value: 220},
];

beforeEach(() => {
  vi.spyOn(publicFunds, "hosted", "get").mockReturnValue(false);
});

it("uses the last close on or before the cutoff and recalculates without refetching", async () => {
  const request = vi.fn(async () => Response.json({symbol: "BRK-B", prices}));
  vi.stubGlobal("fetch", request);
  const {result, rerender} = renderHook(({symbols, period}) => useReturns(symbols, period), {
    initialProps: {symbols: ["", "BRK-B", "BRK-B"], period: 1}, wrapper: StrictMode,
  });
  expect(result.current).toEqual({"BRK-B": {cagr: null, loading: true, archive: false}});
  await waitFor(() => expect(result.current["BRK-B"].start).toBe("2024-11-08"));
  expect(result.current["BRK-B"].cagr).toBeCloseTo(100 * ((220 / 133.1) ** (365 / 367) - 1));
  expect(result.current["BRK-B"].partial).toBe(false);
  rerender({symbols: ["BRK-B"], period: 2});
  expect(result.current["BRK-B"].start).toBe("2023-11-10");
  expect(result.current["BRK-B"].cagr).toBeCloseTo(100 * (Math.sqrt(220 / 121) - 1));
  rerender({symbols: ["BRK-B"], period: 10});
  expect(result.current["BRK-B"]).toMatchObject({start: "2021-11-10", end: "2025-11-10", partial: true});
  expect(result.current["BRK-B"].cagr).toBeCloseTo(100 * (2.2 ** .25 - 1));
  expect(request).toHaveBeenCalledExactlyOnceWith("/api/backtest/BRK-B", expect.anything());
});

it("withholds a one-year rate if the last close before the cutoff is years too early", async () => {
  vi.stubGlobal("fetch", async () => Response.json({symbol: "VOO", prices: [
    {date: "2023-12-29", value: 50}, {date: "2026-01-02", value: 100}, {date: "2026-12-31", value: 105},
  ]}));
  const {result, rerender} = renderHook(period => useReturns(["VOO"], period), {initialProps: 1});
  await waitFor(() => expect(result.current.VOO).toMatchObject({cagr: null, error: /start of the selected period/}));
  rerender(3);
  expect(result.current.VOO.start).toBe("2023-12-29");
  expect(result.current.VOO.cagr).toBeCloseTo(28);
});

it("keeps each holding independent when one history is short, invalid, or unavailable", async () => {
  vi.stubGlobal("fetch", async (url: string) => {
    const symbol = url.split("/").at(-1);
    if (symbol === "NEW") return Response.json({symbol, prices: prices.slice(-2)});
    if (symbol === "BAD") return Response.json({symbol: "OTHER", prices});
    if (symbol === "MISSING") return Response.json({detail: "Ticker not found."}, {status: 404});
    return Response.json({symbol, prices});
  });
  const {result} = renderHook(() => useReturns(["NEW", "BAD", "MISSING", "VOO"], 1));
  await waitFor(() => expect(result.current.VOO.cagr).toBeGreaterThan(50));
  expect(result.current.NEW).toMatchObject({cagr: null, partial: true, start: "2024-11-11", error: /year/});
  expect(result.current.BAD).toMatchObject({cagr: null, error: /Invalid/});
  expect(result.current.MISSING).toMatchObject({cagr: null, error: "Ticker not found."});
});

it("distinguishes archived closes from live TSP coverage on the hosted site", async () => {
  vi.spyOn(publicFunds, "hosted", "get").mockReturnValue(true);
  const request = vi.fn(async (url: string) => {
    if (url === "/data/history/SPY.json") return Response.json({symbol: "SPY", prices: [
      {date: "2016-11-10", value: 100}, {date: "2017-11-10", value: 110},
    ]});
    return Response.json({symbol: "TSP-C", prices});
  });
  vi.stubGlobal("fetch", request);
  const {result} = renderHook(() => useReturns(["SPY", "TSP-C", "OTHER"], 1));
  await waitFor(() => expect(result.current["TSP-C"].end).toBe("2025-11-10"));
  expect(result.current["TSP-C"].archive).toBe(false);
  expect(result.current.SPY).toMatchObject({archive: true, end: "2017-11-10", partial: false});
  expect(result.current.SPY.cagr).toBeCloseTo(10);
  expect(result.current.OTHER.error).toMatch(/TSP/);
  expect(request.mock.calls.map(([url]) => url).sort()).toEqual(["/api/backtest/TSP-C", "/data/history/SPY.json"]);
});

it("reuses recent Backtest closes and refreshes expired entries", async () => {
  const request = vi.fn(async () => Response.json({symbol: "BND", prices}));
  vi.stubGlobal("fetch", request);
  const {result, rerender} = renderHook((symbols: string[]) => ({
    cache: useTabCache(), history: useReturns(symbols, 1),
  }), {initialProps: [] as string[], wrapper: TabCacheProvider});
  result.current.cache.prices.set("VTI", {at: Date.now(), prices});
  result.current.cache.prices.set("BND", {at: Date.now() - 120_000, prices});
  rerender(["VTI", "BND"]);
  await waitFor(() => expect(result.current.history.BND.end).toBe("2025-11-10"));
  expect(result.current.history.VTI.end).toBe("2025-11-10");
  rerender([]);
  rerender(["BND"]);
  await waitFor(() => expect(result.current.history.BND.end).toBe("2025-11-10"));
  expect(request).toHaveBeenCalledExactlyOnceWith("/api/backtest/BND", expect.anything());
});

it("caps simultaneous requests and cancels only removed tickers and unmounted work", async () => {
  const signals = new Map<string, AbortSignal>();
  const finish = new Map<string, () => void>();
  const request = vi.fn((url: string, {signal}: RequestInit) => new Promise<Response>(resolve => {
    const symbol = url.split("/").at(-1)!;
    signals.set(symbol, signal!);
    finish.set(symbol, () => resolve(Response.json({symbol, prices})));
  }));
  vi.stubGlobal("fetch", request);
  const {result, rerender, unmount} = renderHook((symbols: string[]) => useReturns(symbols, 5), {
    initialProps: ["A", "B", "C", "D", "E", "F"],
  });
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  rerender(["F", "E", "D", "B", "C"]);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(5));
  expect(signals.get("A")?.aborted).toBe(true);
  expect(signals.get("B")?.aborted).toBe(false);
  await act(async () => { finish.get("A")!(); finish.get("E")!(); });
  expect(result.current.A).toBeUndefined();
  expect(result.current.E.end).toBe("2025-11-10");
  await waitFor(() => expect(request).toHaveBeenCalledTimes(6));
  unmount();
  expect(signals.get("B")?.aborted).toBe(true);
  expect(signals.get("F")?.aborted).toBe(true);
  expect(signals.get("E")?.aborted).toBe(false);
});
