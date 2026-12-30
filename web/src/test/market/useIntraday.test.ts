import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useIntraday } from "../../features/market/useIntraday";
import { useMarket } from "../../features/market/useMarket";

const bar = {date: "2026-12-16T14:30:00Z", open: 100, low: 99, high: 106, value: 105};
function event(frame: object) {
  return "data: " + JSON.stringify({configured: true, source: "Tiingo", session: "2026-12-16",
    previous_session: "2026-12-15", ...frame}) + "\n\n";
}

function stream() {
  let writer!: ReadableStreamDefaultController<Uint8Array>;
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({start(controller) { writer = controller; }, cancel});
  const response = new Response(body, {headers: {"Content-Type": "text/event-stream"}});
  return {response, cancel, close: () => writer.close(),
    send: (text: string) => writer.enqueue(new TextEncoder().encode(text))};
}

it("lets the daily summary settle while closing quotes sleep until the next opening", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-16T23:15:00Z"));
  const feed = stream();
  const opening = "2026-12-17T14:30:00Z";
  const quotes = vi.fn().mockResolvedValueOnce(feed.response)
    .mockImplementation(() => Response.json({configured: true, session: "2026-12-16", refresh_at: opening}));
  const summary = vi.fn(() => Response.json({as_of: "2026-12-16T23:00:00Z", indicators: [{id: "spy", history: []}],
    sectors: [], warnings: [], refresh_at: "2026-12-17T00:05:00Z"}));
  vi.stubGlobal("fetch", async (url: string) => url.endsWith("summary") ? summary() : quotes());
  const {result} = renderHook(() => {
    const market = useMarket(true);
    useIntraday(true, market.revision);
    return market;
  });
  await act(async () => feed.send(event({done: true, refresh_at: opening, bars: {spy: [bar]}})));
  await act(async () => vi.advanceTimersByTimeAsync(50 * 60_000));
  expect(summary).toHaveBeenCalledTimes(2);
  expect(quotes).toHaveBeenCalledTimes(1);
  await act(async () => result.current.onRefresh());
  expect(summary).toHaveBeenCalledTimes(3);
  expect(quotes).toHaveBeenCalledTimes(2);
  vi.setSystemTime(new Date("2026-12-17T14:29:50Z"));
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(quotes).toHaveBeenCalledTimes(2);
  vi.setSystemTime(new Date(opening));
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(quotes).toHaveBeenCalledTimes(3);
});

it("merges fragmented and batched events while isolating malformed bars", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-16T14:35:00Z"));
  const feed = stream();
  const load = vi.fn(async () => feed.response);
  vi.stubGlobal("fetch", load);
  const {result} = renderHook(() => useIntraday(true));
  const spy = event({bars: {spy: [bar]}, previous_closes: {spy: 98}});
  await act(async () => feed.send(spy.slice(0, -1)));
  expect(result.current.feed).toBeUndefined();
  await act(async () => feed.send("\n" + event({bars: {qqq: [{...bar, high: 90}]}})
    + event({bars: {vxn: [bar]}, previous_closes: {vxn: 104}})
    + event({sectors: {XLK: 1}, sector_as_of: bar.date})
    + event({done: true, warning: null, bars: {}, sectors: {}})));
  expect(result.current.feed?.bars).toEqual({spy: [bar], vxn: [bar]});
  expect(result.current.feed?.previous_closes).toEqual({spy: 98, vxn: 104});
  expect(result.current.feed?.sectors).toEqual({XLK: 1});
  expect(result.current.warning).toBeTruthy();
  expect(load).toHaveBeenCalledTimes(1);
  expect(feed.cancel).toHaveBeenCalledTimes(1);
});

it("discards invalid previous closes and off-session sectors without losing valid bars", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, session: "2026-12-16", bars: {spy: [bar], qqq: [bar]},
    previous_closes: {spy: -1, qqq: "100"}, sectors: {XLK: 1}, sector_as_of: "2026-12-15T21:00:00Z",
  })));
  const {result} = renderHook(() => useIntraday(true));
  await act(async () => {});
  expect(result.current.feed?.bars).toEqual({spy: [bar], qqq: [bar]});
  expect(result.current.feed?.previous_closes).toEqual({});
  expect(result.current.feed?.sectors).toEqual({});
  expect(result.current.feed?.sector_as_of).toBeNull();
});

it.each(["timeout", "truncated", "invalid JSON"])("retains verified prices on %s without a retry", async failure => {
  vi.useFakeTimers();
  const feed = stream();
  const load = vi.fn(async () => feed.response);
  vi.stubGlobal("fetch", load);
  const {result} = renderHook(() => useIntraday(true));
  await act(async () => feed.send(event({bars: {spy: [bar]}})));
  expect(result.current.feed?.bars.spy).toEqual([bar]);
  expect(result.current.warning).toBeFalsy();
  await act(async () => {
    if (failure === "timeout") await vi.advanceTimersByTimeAsync(20_000);
    else if (failure === "truncated") feed.close();
    else feed.send("data: not-json\n\n");
  });
  expect(result.current.feed?.bars.spy).toEqual([bar]);
  expect(result.current.warning).toBeTruthy();
  expect(load).toHaveBeenCalledTimes(1);
});

it("clears quotes quietly when a local feed becomes unconfigured", async () => {
  const feed = stream();
  const load = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json({
    configured: true, session: "2026-12-16", bars: {spy: [bar], qqq: []},
  })).mockResolvedValueOnce(feed.response);
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook(revision => useIntraday(true, revision), {initialProps: 1});
  await act(async () => {});
  expect(result.current.feed?.bars.spy).toEqual([bar]);
  rerender(2);
  await act(async () => feed.send(event({configured: false, session: null, done: true})));
  expect(result.current).toEqual({settled: true});
  expect(load).toHaveBeenCalledTimes(2);
});

it("keeps verified earlier intervals when another worker returns only the tail", async () => {
  const base = {configured: true, session: "2026-12-16", source: "Yahoo Finance"};
  const next = {...bar, date: "2026-12-16T14:35:00Z"};
  const correction = {...next, value: 106};
  const latest = {...bar, date: "2026-12-16T14:40:00Z"};
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({...base, bars: {spy: [bar, next]}}))
    .mockResolvedValueOnce(Response.json({...base, bars: {spy: [correction, latest]}})));
  const {result, rerender} = renderHook(n => useIntraday(true, n), {initialProps: 1});
  await act(async () => {});
  rerender(2);
  await act(async () => {});
  expect(result.current.feed?.bars.spy).toEqual([bar, correction, latest]);
});

it("keeps the final candle when a later response has only the official auction price", async () => {
  const base = {configured: true, session: "2026-12-16", source: "Yahoo Finance"};
  const last = {...bar, date: "2026-12-16T20:55:00Z"};
  const print = {date: "2026-12-16T21:00:00Z", open: 110, high: 110, low: 110, value: 110, closing_print: true};
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({...base, bars: {spy: [bar, last]}}))
    .mockResolvedValueOnce(Response.json({...base, bars: {spy: [bar, print]}})));
  const {result, rerender} = renderHook(n => useIntraday(true, n), {initialProps: 1});
  await act(async () => {});
  rerender(2);
  await act(async () => {});
  expect(result.current.feed?.bars.spy).toEqual([bar, {...last, high: 110, value: 110}]);
  expect(result.current.warning).toBeFalsy();
});

it("keeps a known auction price throughout a streamed refresh that restores the closing candle", async () => {
  const print = {date: "2026-12-16T21:00:00Z", open: 110, high: 110, low: 110, value: 110, closing_print: true};
  const last = {...bar, date: "2026-12-16T20:55:00Z", value: 101};
  const first = stream(), second = stream(), third = stream();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response)
    .mockResolvedValueOnce(third.response));
  const {result, rerender} = renderHook(n => useIntraday(true, n), {initialProps: 1});
  await act(async () => first.send(event({done: true, bars: {spy: [bar, print]}})));
  rerender(2);
  await act(async () => second.send(event({bars: {spy: [bar, last]}})));
  const expected = [bar, {...last, high: 110, value: 110}];
  expect(result.current.feed?.bars.spy).toEqual(expected);
  await act(async () => second.send(event({bars: {qqq: [last]}}) + event({done: true})));
  expect(result.current.feed?.bars.spy).toEqual(expected);
  expect(result.current.warning).toBeFalsy();
  rerender(3);
  await act(async () => third.send(event({done: true, bars: {spy: [bar, last], qqq: [last]}})));
  expect(result.current.feed?.bars.spy).toEqual(expected);
});

it("expires provisional sectors from their observation time while a refresh is still streaming", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-16T14:39:50Z"));
  const feed = stream();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(feed.response));
  const {result} = renderHook(() => useIntraday(true));
  await act(async () => feed.send(event({sectors: {XLK: 1}, sector_as_of: bar.date})));
  await act(async () => vi.advanceTimersByTimeAsync(5_000));
  await act(async () => feed.send(event({bars: {spy: [bar]}})));
  expect(result.current.feed?.sectors).toEqual({XLK: 1});
  await act(async () => vi.advanceTimersByTimeAsync(5_001));
  expect(result.current.feed).toMatchObject({sector_as_of: null, sectors: {}, bars: {spy: [bar]}});
  await act(async () => feed.send(event({done: true})));
  expect(result.current.feed?.sector_as_of).toBeNull();
});

it("retains newer bars and sector prices across partial or failed refreshes and clears the warning on recovery", async () => {
  vi.useFakeTimers();
  const last = {...bar, date: "2026-12-16T20:55:00Z"};
  const close = {configured: true, session: "2026-12-16", bars: {spy: [last], qqq: [last]},
    sectors: {XLK: 2}, sector_as_of: "2026-12-16T21:00:00Z"};
  vi.stubGlobal("fetch", vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json(close))
    .mockResolvedValueOnce(Response.json({...close, bars: {spy: [bar]}, sectors: {XLK: 1}, sector_as_of: bar.date}))
    .mockResolvedValueOnce(Response.json({configured: true, session: "2026-12-15", bars: {}}))
    .mockResolvedValueOnce(Response.json({}, {status: 503}))
    .mockResolvedValueOnce(Response.json(close)));
  const {result} = renderHook(() => useIntraday(true));
  await act(async () => {});
  for (let i = 0; i < 3; i++) {
    await act(async () => vi.advanceTimersByTimeAsync(300_000));
    expect(result.current.feed).toMatchObject(close);
    expect(result.current.warning).toBeTruthy();
  }
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(result.current.feed).toMatchObject(close);
  expect(result.current.warning).toBeFalsy();
});

it("keeps pending same-session quotes, clears them at rollover and cancels on exit", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-16T14:35:00Z"));
  const first = stream(), second = stream(), third = stream();
  const load = vi.fn<typeof fetch>().mockResolvedValueOnce(first.response)
    .mockResolvedValueOnce(second.response).mockResolvedValueOnce(third.response);
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook(revision => useIntraday(revision > 0, revision), {initialProps: 1});
  await act(async () => first.send(event({done: true, bars: {spy: [bar], qqq: [bar]},
    previous_closes: {spy: 101}, sectors: {XLK: 1}, sector_as_of: bar.date})));
  rerender(2);
  const fresh = {...bar, value: 106};
  await act(async () => second.send(event({bars: {qqq: [fresh]}})));
  expect(result.current.feed?.bars).toEqual({spy: [bar], qqq: [fresh]});
  expect(result.current.feed?.sectors).toEqual({XLK: 1});
  rerender(3);
  expect(second.cancel).toHaveBeenCalledTimes(1);
  const tomorrow = {...bar, date: "2026-12-17T14:30:00Z"};
  await act(async () => third.send(event({session: "2026-12-17", previous_session: "2026-12-16", bars: {vix: [tomorrow]}})));
  expect(result.current.feed?.bars).toEqual({vix: [tomorrow]});
  expect(result.current.feed?.sectors).toEqual({});
  expect(result.current.feed?.previous_closes).toEqual({});
  rerender(0);
  expect(third.cancel).toHaveBeenCalledTimes(1);
  expect(result.current).toEqual({});
  expect(load).toHaveBeenCalledTimes(3);
});
