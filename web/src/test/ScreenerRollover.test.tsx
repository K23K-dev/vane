import { act, render, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { TabCacheProvider } from "../lib/tabCache";
import { useScreener } from "../features/screener/useScreener";

const close = "2026-12-29T16:23:00-05:00";
const tomorrow = "2026-12-30T16:23:00-05:00";
const minute = 60_000;

function snapshot(next_check: string, day = 28, asset = "stock") {
  const dates = Array.from({length: 64}, (_, i) => new Date(Date.UTC(2026, 11, day - 63 + i)).toISOString().slice(0, 10));
  return {
    asset, as_of: dates.at(-1), dates, universe_size: 1, stale: false,
    directory: {source: "neon", next_check, as_of: dates.at(-1), exchanges: {NYSE: 1}, priced: 1, intraday: false, bulk: []},
    rows: [{symbol: "ABC", name: "Example", sector: "Other", price: day, history: [], eps_growth: null, pe: null}],
  };
}

function setup(before = 1000) {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(close) - before);
  const request = vi.fn<(url: string, options: RequestInit) => Promise<Response>>();
  vi.stubGlobal("fetch", async (url: string, options: RequestInit) =>
    url.includes("treasury") ? Response.json({rates: []}) : request(url, options));
  return request;
}

const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it.each(["stock", "etf"] as const)("rolls %s prices at the server deadline, preserving filters after manual refresh", async asset => {
  const path = asset === "stock" ? "/api/screener" : "/api/screener?asset=etf";
  const request = setup()
    .mockResolvedValueOnce(Response.json(snapshot(close, 28, asset)))
    .mockResolvedValueOnce(Response.json(snapshot(close, 28, asset)))
    .mockResolvedValueOnce(Response.json(snapshot(tomorrow, 29, asset)));
  const {result} = renderHook(() => useScreener(asset));
  await advance(0);
  const screen = {...result.current.screen, filters: {...result.current.screen.filters, search: "ABC"}};
  act(() => result.current.setScreen(screen));
  await act(async () => result.current.refresh());
  await advance(999);
  expect(request).toHaveBeenCalledTimes(2);
  await advance(1);
  expect(request.mock.calls.map(([url]) => url)).toEqual([path, path + (asset === "stock" ? "?" : "&") + "refresh=true", path]);
  expect(result.current.data?.as_of).toBe("2026-12-29");
  expect(result.current.screen).toEqual(screen);
});

it("defers a hidden check and coalesces visibility and focus events", async () => {
  const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  const request = setup()
    .mockResolvedValueOnce(Response.json(snapshot(close)))
    .mockResolvedValueOnce(Response.json(snapshot(tomorrow, 29)));
  renderHook(() => useScreener("stock"));
  await advance(0);
  visibility.mockReturnValue("hidden");
  document.dispatchEvent(new Event("visibilitychange"));
  await advance(2 * minute);
  expect(request).toHaveBeenCalledTimes(1);
  visibility.mockReturnValue("visible");
  await act(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("focus"));
  });
  expect(request).toHaveBeenCalledTimes(2);
});

it("uses the Neon deadline across tab switches even when the ordinary cache timeout differs", async () => {
  const request = setup(20 * minute)
    .mockResolvedValueOnce(Response.json(snapshot(close)))
    .mockResolvedValueOnce(Response.json(snapshot("2026-12-29T16:24:00-05:00")))
    .mockResolvedValueOnce(Response.json(snapshot(tomorrow, 29)));
  function Tab() {
    const {data} = useScreener("stock");
    return <output>{data?.as_of}</output>;
  }
  const visible = <TabCacheProvider><Tab/></TabCacheProvider>;
  const hidden = <TabCacheProvider>{null}</TabCacheProvider>;
  const view = render(visible);
  await advance(0);
  view.rerender(hidden);
  await advance(16 * minute);
  view.rerender(visible);
  await advance(0);
  expect(request).toHaveBeenCalledTimes(1);
  await advance(4 * minute);
  expect(request).toHaveBeenCalledTimes(2);
  view.rerender(hidden);
  await advance(minute);
  expect(request).toHaveBeenCalledTimes(2);
  view.rerender(visible);
  await advance(0);
  expect(request).toHaveBeenCalledTimes(3);
  expect(view.container).toHaveTextContent("2026-12-29");
});

it("keeps the last good snapshot and backs off failed checks and repeated expired deadlines", async () => {
  const request = setup()
    .mockResolvedValueOnce(Response.json(snapshot(close)))
    .mockResolvedValueOnce(Response.json({detail: "Offline"}, {status: 500}))
    .mockResolvedValueOnce(Response.json(snapshot(close)))
    .mockResolvedValueOnce(Response.json(snapshot(tomorrow, 29)));
  const {result} = renderHook(() => useScreener("stock"));
  await advance(1000);
  expect(result.current.data?.as_of).toBe("2026-12-28");
  expect(result.current.error).toBe("Offline");
  window.dispatchEvent(new Event("focus"));
  await advance(minute - 1);
  expect(request).toHaveBeenCalledTimes(2);
  await advance(minute);
  expect(request).toHaveBeenCalledTimes(3);
  await advance(1);
  expect(result.current.error).toBe("");
  expect(result.current.data?.as_of).toBe("2026-12-29");
});

it("aborts a pending rollover when switching to an index and leaves the index alone", async () => {
  const request = setup()
    .mockResolvedValueOnce(Response.json(snapshot(close)))
    .mockImplementationOnce(() => new Promise<Response>(() => {}))
    .mockResolvedValueOnce(Response.json({symbols: ["ABC"]}))
    .mockResolvedValueOnce(Response.json({...snapshot(close, 29), directory: undefined}));
  const {result} = renderHook(() => useScreener("stock"));
  await advance(1000);
  const signal = request.mock.calls[1][1].signal;
  expect(signal?.aborted).toBe(false);
  await act(async () => result.current.chooseScope("sp500"));
  expect(signal?.aborted).toBe(true);
  await advance(20 * minute);
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    "/api/screener", "/api/screener", "/api/screener/universe?index=sp500", "/api/screener?symbols=ABC",
  ]);
});
