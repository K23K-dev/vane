import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useIntraday } from "../../features/market/useIntraday";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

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

it("merges fragmented and batched events while isolating malformed bars", async () => {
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
  expect(result.current).toEqual({});
  expect(load).toHaveBeenCalledTimes(2);
});

it("keeps pending same-session quotes, clears them at rollover and cancels on exit", async () => {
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
