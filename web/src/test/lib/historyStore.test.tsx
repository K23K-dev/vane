import { renderHook, waitFor } from "@testing-library/react";
import { IDBFactory } from "fake-indexeddb";
import { beforeEach, expect, it, vi } from "vitest";
import type { Indicator } from "../../lib/market";
import { readHistory, rememberHistory } from "../../lib/historyStore";
import { useHistory } from "../../lib/useHistory";

const series: Indicator = {
  id: "spx", label: "SPX", unit: "index", as_of: "2026-04-01", value: 105,
  change: 5, change_pct: 5, source: "Test", source_url: "https://example.com", note: null,
  history: [{date:"2026-03-31", value:100, open:99, low:98, high:102},
    {date:"2026-04-01", value:105, open:100, low:99, high:106}],
};
const snapshot = "2026-04-01T22:00:00Z";
const next = "2026-04-01T23:30:00Z";
const reply = (version = snapshot) => Response.json(series, {headers: {"X-Market-Snapshot":version}});

beforeEach(() => {
  vi.useFakeTimers({toFake:["Date"]});
  vi.setSystemTime(new Date("2026-04-01T23:35:00Z"));
  vi.stubGlobal("indexedDB", new IDBFactory());
});
it("waits for a matching summary before using stored SPY history on a 1D visit", async () => {
  const spy = {...series, id: "spy"};
  localStorage.setItem("vane.market-spy.v1", "obsolete");
  await rememberHistory({snapshot, series: spy});
  expect(localStorage.getItem("vane.market-spy.v1")).toBeNull();
  expect(await readHistory("spy", snapshot)).toEqual(spy);
  const load = vi.fn();
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook((stamp?: string) => useHistory("spy", stamp));
  expect(result.current.entry).toBeUndefined();
  rerender(snapshot);
  await waitFor(() => expect(result.current.entry?.series).toEqual(spy));
  expect(load).not.toHaveBeenCalled();
});

it("reuses the full daily history across app mounts until the summary changes", async () => {
  const load = vi.fn().mockResolvedValueOnce(reply()).mockResolvedValueOnce(reply(next));
  vi.stubGlobal("fetch", load);
  const first = renderHook(() => useHistory("spx", snapshot));
  await waitFor(() => expect(first.result.current.entry?.series).toEqual(series));
  first.unmount();
  const second = renderHook(stamp => useHistory("spx", stamp), {initialProps: snapshot});
  await waitFor(() => expect(second.result.current.entry?.snapshot).toBe(snapshot));
  expect(load).toHaveBeenCalledTimes(1);
  second.rerender(next);
  await waitFor(() => expect(second.result.current.entry?.snapshot).toBe(next));
  expect(load).toHaveBeenCalledTimes(2);
  expect(await readHistory("spx", snapshot)).toBeUndefined();
});

it("keeps the Cycles window separate from full SPX history in the tab and IndexedDB", async () => {
  const full = {...series, history: [{...series.history[0], date:"1987-10-19"}, ...series.history]};
  const load = vi.fn().mockResolvedValueOnce(reply()).mockResolvedValueOnce(Response.json(full));
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook((years: number | undefined) =>
    useHistory("spx", snapshot, 0, series, years), {initialProps: 30 as number | undefined});
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  expect(await readHistory("spx", snapshot, 30)).toEqual(series);
  expect(await readHistory("spx", snapshot)).toBeUndefined();
  rerender(undefined);
  expect(result.current.entry).toBeUndefined();
  await waitFor(() => expect(result.current.entry?.series).toEqual(full));
  expect(await readHistory("spx", snapshot)).toEqual(full);
  rerender(30);
  expect(result.current.entry?.series).toEqual(full);
  expect(load.mock.calls.map(([path]) => path)).toEqual(["/api/market/history/spx?years=30", "/api/market/history/spx"]);
});

it("uses an existing full SPX archive on a cold visit to Cycles", async () => {
  await rememberHistory({snapshot, series});
  const load = vi.fn();
  vi.stubGlobal("fetch", load);
  const {result} = renderHook(() => useHistory("spx", snapshot, 0, series, 30));
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  expect(load).not.toHaveBeenCalled();
});

it("skips an invalid stored window and uses the full archive without a network request", async () => {
  const gapped = {...series, history: [{...series.history[0], date:"2026-03-01"}, series.history[1]]};
  await rememberHistory({snapshot, series: gapped, years: 30});
  await rememberHistory({snapshot, series});
  const load = vi.fn();
  vi.stubGlobal("fetch", load);
  const accept = (data: Indicator) => data.history[0].date === "2026-03-31";
  const {result} = renderHook(() => useHistory("spx", snapshot, 0, series, 30, accept));
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  expect(load).not.toHaveBeenCalled();
});

it("refetches the study window when both tab and disk have an unusable full archive", async () => {
  const gapped = {...series, history: [{...series.history[0], date:"2026-03-01"}, series.history[1]]};
  await rememberHistory({snapshot, series: gapped});
  const load = vi.fn().mockResolvedValueOnce(reply());
  vi.stubGlobal("fetch", load);
  const accept = (data: Indicator) => data.history[0].date === "2026-03-31";
  const {result, rerender} = renderHook((windowed: boolean) =>
    useHistory("spx", snapshot, 0, series, windowed ? 30 : undefined, windowed ? accept : undefined),
    {initialProps: false});
  await waitFor(() => expect(result.current.entry?.series).toEqual(gapped));
  expect(load).not.toHaveBeenCalled();
  rerender(true);
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  expect(load).toHaveBeenCalledTimes(1);
  expect(load.mock.calls[0][0]).toBe("/api/market/history/spx?years=30");
});

it("lets Cycles upgrade a close-only full archive from Signals without refetching the whole series", async () => {
  const closes = {...series, history: series.history.map(({date, value}) => ({date, value}))};
  const load = vi.fn().mockResolvedValueOnce(Response.json(closes)).mockResolvedValueOnce(reply());
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook((years: number | undefined) => useHistory("spx", snapshot, 0, series, years),
    {initialProps: undefined as number | undefined});
  await waitFor(() => expect(result.current.entry?.series).toEqual(closes));
  rerender(30);
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  rerender(undefined);
  expect(result.current.entry?.series).toEqual(closes);
  rerender(30);
  expect(result.current.entry?.series).toEqual(series);
  expect(load.mock.calls.map(([path]) => path)).toEqual(["/api/market/history/spx", "/api/market/history/spx?years=30"]);
});

it("refetches close-only SPX after a repair without requiring a new snapshot", async () => {
  const closes = {...series, history:series.history.map(({date,value}) => ({date,value}))};
  await rememberHistory({snapshot, series:closes});
  const load = vi.fn().mockResolvedValueOnce(Response.json(closes)).mockResolvedValueOnce(reply());
  vi.stubGlobal("fetch", load);
  const first = renderHook(() => useHistory("spx", snapshot));
  await waitFor(() => expect(first.result.current.entry?.series).toEqual(closes));
  expect(load).toHaveBeenCalledTimes(1);
  first.unmount();
  const second = renderHook(() => useHistory("spx", snapshot));
  await waitFor(() => expect(second.result.current.entry?.series).toEqual(series));
  expect(load).toHaveBeenCalledTimes(2);
  // A late close-only response must not displace the repaired candles.
  await rememberHistory({snapshot, series:closes});
  expect(await readHistory("spx", snapshot)).toEqual(series);
});

it("ignores corrupt data and expired snapshots and never persists crypto", async () => {
  await rememberHistory({snapshot, series:{...series, history:[{date:"2026-04-01", value: NaN}]}});
  expect(await readHistory("spx", snapshot)).toBeUndefined();
  await rememberHistory({snapshot, series});
  await rememberHistory({snapshot, series:{...series, id:"btc"}});
  expect(await readHistory("btc", snapshot)).toBeUndefined();
  await rememberHistory({snapshot:"1986-1989", series:{...series, id:"vxo"}});
  vi.setSystemTime(Date.now() + 86_400_000);
  expect(await readHistory("spx", snapshot)).toBeUndefined();
  expect(await readHistory("vxo", "1986-1989")).toMatchObject({id:"vxo"});
  vi.setSystemTime(Date.now() + 30 * 86_400_000);
  expect(await readHistory("vxo", "1986-1989")).toBeUndefined();
});

it("rejects a superseded put/call value on disk and over the network despite the same snapshot", async () => {
  const ratio = (value: number): Indicator => ({
    ...series, id: "put_call", unit: "ratio", value, history: [{date: series.as_of!, value}],
  });
  const before = ratio(.74), revised = ratio(.81);
  await rememberHistory({snapshot, series: before});
  const response = (data: Indicator) => Response.json(data, {headers: {"X-Market-Snapshot": snapshot}});
  const load = vi.fn().mockResolvedValueOnce(response({...revised, history: before.history}))
    .mockResolvedValueOnce(response(revised));
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook(revision => useHistory("put_call", snapshot, revision, revised),
    {initialProps: 0});
  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.entry).toBeUndefined();
  rerender(1);
  await waitFor(() => expect(result.current.entry?.series).toEqual(revised));
  expect(await readHistory("put_call", snapshot)).toEqual(revised);
  expect(load).toHaveBeenCalledTimes(2);
});

it.each(["denied","blocked"])("falls back to the network when storage is %s", async state => {
  vi.stubGlobal("indexedDB", {open() {
    if (state === "denied") throw new DOMException("Private mode", "SecurityError");
    return {};
  }});
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply()));
  const {result} = renderHook(() => useHistory("spx", snapshot));
  await waitFor(() => expect(result.current.entry?.series).toEqual(series));
  expect(result.current.failed).toBe(false);
});

it("keeps a previous chart when a new close is missing, retries and rejects mismatched versions", async () => {
  const load = vi.fn().mockResolvedValueOnce(reply()).mockResolvedValueOnce(reply())
    .mockResolvedValueOnce(Response.json({...series, history:[]}))
    .mockResolvedValueOnce(Response.json({...series, value:110}, {headers:{"X-Market-Snapshot":next}}));
  vi.stubGlobal("fetch", load);
  const {result, rerender} = renderHook(({stamp, revision}) =>
    useHistory("spx", stamp, revision, {...series, value:stamp === snapshot ? 105 : 110}),
    {initialProps:{stamp:snapshot, revision:0}});
  await waitFor(() => expect(result.current.entry?.snapshot).toBe(snapshot));
  rerender({stamp:next, revision:1});
  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.entry?.snapshot).toBe(snapshot);
  expect(await readHistory("spx", next)).toBeUndefined();
  rerender({stamp:next, revision:2});
  await waitFor(() => expect(load).toHaveBeenCalledTimes(3));
  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.entry?.series.value).toBe(105);
  rerender({stamp:next, revision:3});
  await waitFor(() => expect(result.current.entry?.snapshot).toBe(next));
  expect(result.current.failed).toBe(false);
});
