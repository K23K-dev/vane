import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { fetchJson } from "../lib/api";

const path = "/api/market/history/spx";
const load = vi.fn<typeof fetch>();
let controller: AbortController;

beforeEach(() => {
  vi.useFakeTimers();
  controller = new AbortController();
  vi.stubGlobal("fetch", load.mockReset());
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it.each(["network", "gateway"])("recovers once from a %s failure and only inspects the successful response", async kind => {
  if (kind === "network") load.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  else load.mockResolvedValueOnce(new Response("upstream", {status: 502}));
  const success = Response.json({id: "spx"}, {headers: {"X-Market-Snapshot": "today"}});
  load.mockResolvedValueOnce(success);
  const inspect = vi.fn();
  const pending = fetchJson(path, controller.signal, inspect);
  await vi.advanceTimersByTimeAsync(0);
  expect(load).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(500);
  await expect(pending).resolves.toEqual({id: "spx"});
  expect(load).toHaveBeenCalledTimes(2);
  expect(inspect).toHaveBeenCalledExactlyOnceWith(success);
  expect(vi.getTimerCount()).toBe(0);
});

it("stops after one retry and preserves the provider explanation", async () => {
  load.mockResolvedValueOnce(Response.json({detail: "Market feed unavailable"}, {status: 503}))
    .mockResolvedValueOnce(new Response("gateway timeout", {status: 504}));
  const failed = expect(fetchJson(path, controller.signal)).rejects.toThrow("Market feed unavailable");
  await vi.runAllTimersAsync();
  await failed;
  expect(load).toHaveBeenCalledTimes(2);
});

it("surfaces invalid JSON without retrying or recording its snapshot", async () => {
  load.mockResolvedValueOnce(new Response("bad JSON"));
  const inspect = vi.fn();
  await expect(fetchJson(path, controller.signal, inspect)).rejects.toThrow(SyntaxError);
  expect(inspect).not.toHaveBeenCalled();
  expect(load).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
});

it.each([
  [path, 404], [path, 429], [path, 503, "30"], ["/api/puts/SPY", 502],
  ["/api/calls/SPY?expiry=2030-10-18&refresh=true", 503], ["/api/earnings?wait=true", 504],
  ["/api/calendar?refresh=true", 503],
] as const)("does not retry %s with status %i", async (url, status, delay?: string) => {
  load.mockResolvedValueOnce(new Response(null, {status, headers: delay ? {"Retry-After": delay} : {}}));
  await expect(fetchJson(url, controller.signal)).rejects.toThrow(`Request failed (${status})`);
  expect(load).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["connection", "body"])("times out a stalled %s without aborting later refreshes", async phase => {
  if (phase === "connection") load.mockReturnValueOnce(new Promise(() => {}));
  else load.mockResolvedValueOnce({ok: true, json: () => new Promise(() => {})} as Response);
  const failed = expect(fetchJson(path, controller.signal)).rejects.toThrow(/timed out/);
  await vi.advanceTimersByTimeAsync(20_000);
  await failed;
  expect(load.mock.calls[0][1]?.signal?.aborted).toBe(true);
  expect(controller.signal.aborted).toBe(false);
  expect(vi.getTimerCount()).toBe(0);
  load.mockResolvedValueOnce(Response.json({id: "spx"}));
  await expect(fetchJson(path, controller.signal)).resolves.toEqual({id: "spx"});
});

it("cancels the retry when the caller leaves and skips requests already aborted", async () => {
  load.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  const failed = expect(fetchJson(path, controller.signal)).rejects.toMatchObject({name: "AbortError"});
  await vi.advanceTimersByTimeAsync(25);
  controller.abort();
  await failed;
  await expect(fetchJson(path, controller.signal)).rejects.toMatchObject({name: "AbortError"});
  expect(load).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
});
