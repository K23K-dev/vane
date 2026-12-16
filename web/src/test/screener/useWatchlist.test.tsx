import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TabCacheProvider } from "../../lib/tabCache";
import { useWatchlist } from "../../features/screener/useWatchlist";

const key = "vane.watchlist.v1";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

it("normalizes class tickers, ignores invalid entries and persists additions and removals", () => {
  localStorage.setItem(key, JSON.stringify([" ma ", "MA", 123, null, "brk.b", "BRK-B", "not valid"]));
  const first = renderHook(useWatchlist);
  expect(first.result.current.persistent).toBe(true);
  expect(first.result.current.symbols).toEqual(new Set(["MA", "BRK-B"]));
  act(() => {
    first.result.current.toggle("  adbe ");
    first.result.current.toggle("Brk.b");
    first.result.current.toggle("bad ticker");
  });
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual(["MA", "ADBE"]);
  first.unmount();
  expect(renderHook(useWatchlist).result.current.symbols).toEqual(new Set(["MA", "ADBE"]));
});

it("recovers from malformed entries and follows changes from other tabs without writing back", () => {
  localStorage.setItem(key, "{");
  const {result} = renderHook(useWatchlist);
  expect(result.current.symbols.size).toBe(0);
  const write = vi.spyOn(Storage.prototype, "setItem");
  function emit(key: string | null, newValue: string | null, storageArea = localStorage) {
    act(() => { window.dispatchEvent(new StorageEvent("storage", {key, newValue, storageArea})); });
  }
  emit(key, '["ma"]');
  emit("other", null);
  emit(key, null, sessionStorage);
  expect(result.current.symbols).toEqual(new Set(["MA"]));
  emit(key, null);
  expect(result.current.symbols.size).toBe(0);
  emit(key, '["ADBE"]');
  emit(null, null);
  expect(result.current.symbols.size).toBe(0);
  expect(write).not.toHaveBeenCalled();
});

it("keeps changes in memory between views after a quota failure and retries on the next edit", () => {
  localStorage.setItem(key, '["MA"]');
  vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => { throw new DOMException("Quota exceeded"); });
  function List() {
    const {symbols, toggle, persistent} = useWatchlist();
    return <button onClick={() => toggle("V")}>{persistent ? "Saved" : "Unsaved"} {[...symbols].join(", ")}</button>;
  }
  const view = render(<TabCacheProvider><List/></TabCacheProvider>);
  fireEvent.click(screen.getByRole("button"));
  expect(screen.getByRole("button")).toHaveTextContent("Unsaved MA, V");
  expect(localStorage.getItem(key)).toBe('["MA"]');
  view.rerender(<TabCacheProvider>{null}</TabCacheProvider>);
  view.rerender(<TabCacheProvider><List/></TabCacheProvider>);
  expect(screen.getByRole("button")).toHaveTextContent("Unsaved MA, V");
  fireEvent.click(screen.getByRole("button"));
  expect(screen.getByRole("button")).toHaveTextContent("Saved MA");
});

it("lets users edit in memory when browser storage is blocked", () => {
  localStorage.setItem(key, '["V"]');
  const blocked = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new DOMException("Blocked"); });
  const {result} = renderHook(useWatchlist);
  expect(result.current.persistent).toBe(false);
  act(() => {
    result.current.toggle("MA");
    result.current.toggle("ADBE");
  });
  expect(result.current.symbols).toEqual(new Set(["MA", "ADBE"]));
  expect(result.current.persistent).toBe(false);
  blocked.mockRestore();
  act(() => result.current.toggle("ADBE"));
  expect(result.current.persistent).toBe(true);
  expect(result.current.symbols).toEqual(new Set(["V", "MA"]));
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual(["V", "MA"]);
});
