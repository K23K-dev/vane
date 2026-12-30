import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useMarketScan } from "../features/screener/useMarketScan";
import { clearFilters, defaultSort, visibleColumns, type ScreenState, type Snapshot } from "../features/screener/screen";
import { formatValue, matchesRule, type Rule } from "../features/screener/catalog";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const above = (key: string, value = 0): Rule => ({key, op: "gt", value});
const state = (rules: Rule[], asset: "stock" | "etf" = "stock"): ScreenState =>
  ({rules, filters: clearFilters, sort: defaultSort(asset), period: 3, view: "Overview"});

function mount(asset: "stock" | "etf", initial: ScreenState, respond: (params: URLSearchParams) => object, indexed = true) {
  const bulk = ["S038", "S041", "S046", "S043", "S162", "S108", "S259", "S018", "S168", "E107", "E109", "E113", "E007"];
  const as_of = "2026-12-29";
  const data: Snapshot = {
    asset, as_of, dates: [as_of], stale: false, universe_size: 2,
    directory: {as_of, exchanges: {NYSE: 2}, priced: 2, intraday: false, bulk, indexed},
    rows: ["ABC", "DEF"].map(symbol => ({
      symbol, name: symbol, sector: "Other", price: 100, history: [], pe: null, eps_growth: null,
      metrics: {S038: 100, [asset === "stock" ? "S162" : "E107"]: symbol === "ABC" ? null : 1e10},
    })),
  };
  const requests: URLSearchParams[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    const query = new URL(url, "http://localhost").searchParams;
    requests.push(query);
    return Response.json({asset, as_of, ...respond(query)});
  });
  const hook = renderHook((screen: ScreenState) => useMarketScan(data, screen,
    visibleColumns(asset, screen.view, screen.rules, "", true), undefined), {initialProps: initial});
  return {...hook, requests};
}

it.each(["stock", "etf"] as const)("uses recovered %s size when planning a second filter", async asset => {
  const size = asset === "stock" ? "S162" : "E107", detail = asset === "stock" ? "S116" : "E909";
  const {result, rerender} = mount(asset, state([above(detail)], asset), query => query.get("kind") === "details"
    ? {items: {ABC: {metrics: {[size]: 1e11, [detail]: 5}}, DEF: {metrics: {[detail]: 5}}}}
    : {items: {ABC: {metrics: {S027: 2}}}});
  await waitFor(() => expect(result.current.checked).toBe(2));
  rerender(state([above(size, 5e10)], asset));
  expect(result.current.rows.map(r => r.symbol)).toEqual(["ABC"]);
  rerender(state([above(size, 5e10), above("S027", 1)], asset));
  await waitFor(() => expect(result.current.checked).toBe(1));
  expect(result.current.total).toBe(1);
  expect(result.current.rows.map(r => r.symbol)).toEqual(["ABC"]);
});

it("uses fresh financials, keeps the directory close and shares one trailing P/E column", async () => {
  const {result, rerender} = mount("stock", state([above("S116"), above("S102")]), query => query.has("symbols")
    ? {items: {ABC: {metrics: {S116: -2, S102: 101, S168: 20, S038: 120}, retrieved: "2026-12-29T16:12:00Z"},
        DEF: {metrics: {S116: -2, S102: 101}}}}
    : {items: {ABC: {metrics: {S116: 5, S168: 30}, missing: ["intraday"], retrieved: "2026-12-29T16:00:00Z"}}});
  await waitFor(() => expect(result.current.checked).toBe(2));
  expect(result.current.rows).toHaveLength(0);
  const rules = [above("S168")];
  rerender(state(rules));
  expect(result.current.rows[0]).toMatchObject({symbol: "ABC", pe: 20, retrieved: "2026-12-29T16:12:00Z",
    metrics: {S116: -2, S102: 101, S038: 100, S168: 20}});
  const columns = visibleColumns("stock", "Overview", rules, "", true);
  expect(columns).toContain("S168");
  expect(columns).not.toContain("pe");
});

it("does not spend a provider retry on sort or threshold edits", async () => {
  const initial = state([above("S027")], "etf");
  const {result, rerender, requests} = mount("etf", initial, () => ({items: {}, throttled: true}), false);
  act(() => result.current.togglePause());
  rerender({...initial, sort: {by: "price", ascending: true}});
  expect(result.current.paused).toBe(true);
  act(() => result.current.togglePause());
  await waitFor(() => expect(result.current.warning).toMatch(/rate limit/i));
  rerender(state([above("S027", 1)], "etf"));
  expect(result.current.pending).toBe(false);
  expect(result.current.warning).toMatch(/rate limit/i);
  expect(requests).toHaveLength(1);
});

it("rechecks an earlier partial index before fetching remaining histories", async () => {
  let now = Date.now();
  vi.spyOn(Date, "now").mockImplementation(() => now);
  const first = {...state([], "etf"), view: "Performance", filters: {...clearFilters, search: "ABC"}};
  const {result, rerender, requests} = mount("etf", {...first, sort: {by: "change", ascending: false}}, query =>
    query.has("fields") ? {items: {ABC: {metrics: {S027: 2}}, DEF: {metrics: {S027: 3}}}}
      : {items: {ABC: {metrics: {S027: 2}, history: [90, 100]}}});
  await waitFor(() => expect(result.current.checked).toBe(1));
  now += 91_000;
  rerender(state([above("S027", 1)], "etf"));
  await waitFor(() => expect(result.current.checked).toBe(2));
  expect(requests).toHaveLength(2);
  expect(requests[1].get("fields")).toContain("S027");
  expect(requests[1].has("symbols")).toBe(false);
});

it("retries only when a benchmark gap affects the requested window or crossover", async () => {
  const partial = {metrics: {S027: 2, "S027.63": 2, "S097.200": 95}, missing: ["S027:prior", "S027.126"]};
  const {result, rerender, requests} = mount("stock", state([above("S027")]), () => ({items: {ABC: partial, DEF: partial}}), false);
  await waitFor(() => expect(result.current.checked).toBe(2));
  rerender(state([above("S097.200")]));
  expect(result.current.rows).toHaveLength(2);
  expect(requests).toHaveLength(1);
  rerender(state([{key: "S027", op: "up", value: 1}]));
  await waitFor(() => expect(result.current.partial).toBe(true));
  expect(result.current.checked).toBe(0);
  expect(requests).toHaveLength(3);
});

it("retries failed distributions without treating a missing yield as zero", async () => {
  const initial = {metrics: {E115: 10}, missing: ["distributions"]};
  const recovered = {metrics: {E115: 10, E909: 3}};
  const {result, requests} = mount("etf", state([above("E909")], "etf"), query => {
    const item = query.has("symbols") ? recovered : initial;
    return {items: {ABC: item, DEF: item}};
  });
  await waitFor(() => expect(result.current.checked).toBe(2));
  expect(requests).toHaveLength(2);
  expect(result.current.rows).toHaveLength(2);
});

it("preserves four decimals for sub-dollar thresholds and previous closes", () => {
  const below = {price: 0.9999};
  expect(formatValue("S038", below.price)).toBe("$0.9999");
  expect(matchesRule(below, {key: "S038", op: "gte", value: 1})).toBe(false);
  expect(matchesRule({price: 1, previous: {S038: 0.9999}}, {key: "S038", op: "up", value: 0.9999})).toBe(true);
});
