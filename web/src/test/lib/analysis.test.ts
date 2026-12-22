import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { findFractals } from "../../features/cycles/fractals";
import { analysis } from "../../lib/analysis";

const workers: TestWorker[] = [];
class TestWorker {
  constructor() { workers.push(this); }
  postMessage = vi.fn();
  terminate = vi.fn();
  onmessage!: (event: {data: unknown}) => void;
  onerror!: (event: ErrorEvent) => void;
}

beforeEach(() => {
  workers.length = 0;
  vi.stubGlobal("Worker", TestWorker);
});

it("interrupts obsolete searches and never displays a result for a different query", async () => {
  const fallback = vi.fn(findFractals);
  const search = analysis("findFractals", fallback);
  const first: Parameters<typeof findFractals> = [[], 63, new Map([[1, 4]])];
  const next: Parameters<typeof findFractals> = [[], 252];
  const view = renderHook(args => search.useResult(args), {initialProps: first});
  expect(workers[0].postMessage).toHaveBeenCalledWith({name: "findFractals", args: first});
  await act(async () => view.rerender(next));
  expect(workers[0].terminate).toHaveBeenCalledOnce();
  await act(async () => workers[0].onmessage({data: {value: "late"}}));
  expect(view.result.current).toBeUndefined();
  const answer = findFractals(...next);
  await act(async () => workers[1].onmessage({data: {value: answer}}));
  expect(view.result.current).toEqual(answer);
  expect(workers[1].terminate).toHaveBeenCalledOnce();
  view.rerender(first);
  expect(view.result.current).toBeUndefined();
  await act(async () => view.unmount());
  expect(workers[2].terminate).toHaveBeenCalledOnce();
  expect(fallback).not.toHaveBeenCalled();
});

it("falls back when worker loading fails but preserves calculation errors without replay", async () => {
  const fallback = vi.fn(findFractals);
  const search = analysis("findFractals", fallback);
  const {signal} = new AbortController();
  const blocked = search.run([[], 63], signal);
  workers[0].onerror(new ErrorEvent("error"));
  await expect(blocked).resolves.toEqual(findFractals([], 63));
  expect(workers[0].terminate).toHaveBeenCalledOnce();
  const failed = search.run([[], 63], signal);
  workers[1].onmessage({data: {error: "Invalid input"}});
  await expect(failed).rejects.toThrow("Invalid input");
  expect(fallback).toHaveBeenCalledOnce();
});
