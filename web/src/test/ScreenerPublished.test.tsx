import { fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { TabCacheProvider } from "../lib/tabCache";
import Screener from "../features/screener/Screener";
import { useMarketScan } from "../features/screener/useMarketScan";
import { clearFilters, defaultSort, visibleColumns, type ScreenState, type Snapshot } from "../features/screener/screen";

const as_of = "2026-12-29";
const version = "2026-12-29T21:23:00+00:00";
const bulk = ["S038", "S041", "S046", "S043", "S162", "S108", "S259", "S018", "E107", "E109", "E113", "E007"];
function published(asset: "stock" | "etf"): Snapshot {
  return {
    asset, as_of, stale: false, universe_size: 3,
    dates: Array.from({length: 64}, (_, i) => new Date(Date.UTC(2026, 11, 29 - 63 + i)).toISOString().slice(0, 10)),
    directory: {as_of, version, source: "neon", indexed: true, priced: 3, intraday: false, exchanges: {NYSE: 3}, bulk},
    rows: (asset === "stock" ? ["ABC", "DEF", "GHI"] : ["QQQ", "SPY", "VOO"]).map((symbol, i) => ({
      symbol, name: symbol + " name", sector: "Other", price: 100, history: [], pe: null, eps_growth: null,
      metrics: {S038: 100, [asset === "stock" ? "S162" : "E107"]: 100 - i,
        S009: ["S&P 500 / Nasdaq-100", "S&P 500", "Neither"][i]},
    })),
  };
}

// The catalog selects filing labels at import time in the hosted build.
vi.hoisted(() => {vi.stubEnv("VITE_HOSTED_RESEARCH", "1");});
beforeEach(() => {vi.stubEnv("VITE_HOSTED_RESEARCH", "1");});

const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", {name}));

it("opens the hosted screener directly and reads both published markets without sign-in or writes", async () => {
  window.history.replaceState({}, "", "/?view=screener");
  const {default: App} = await import("../App");
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (url: string, options: RequestInit) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    expect(options.method ?? "GET").toBe("GET");
    expect(new Headers(options.headers).has("Authorization")).toBe(false);
    requests.push(url);
    return Response.json(published(url.endsWith("=etf") ? "etf" : "stock"));
  });
  render(<App/>);
  await screen.findByText("GHI");
  expect(screen.getByRole("link", {name: "Screener"})).toHaveAttribute("aria-current", "page");
  expect(screen.queryByLabelText("Access key")).toBeNull();
  expect(screen.queryByRole("button", {name: /Sign in|Sign out/})).toBeNull();
  click("Market");
  click("S&P 500");
  expect(screen.queryByText("GHI")).toBeNull();
  expect(screen.getByText("DEF")).toBeVisible();
  click("Market");
  click("Nasdaq-100");
  expect(screen.queryByText("DEF")).toBeNull();
  expect(screen.getByText("ABC")).toBeVisible();
  click("Stock Screener");
  expect(screen.getByRole("button", {name:"Bonds"})).toBeVisible();
  click("ETFs");
  await screen.findByText("QQQ");
  click("Refresh");
  await waitFor(() => expect(requests).toEqual([
    "/api/screener?asset=stock", "/api/screener?asset=etf", "/api/screener?asset=etf",
  ]));
});

const filing = "https://www.sec.gov/Archives/edgar/data/1100663/000000000000000000/primary_doc.xml";
function bonds(scope = ""): Snapshot {
  const row = {history: [], sector: "Bond", price: null, pe: null, eps_growth: null};
  const terms = {B015: "2031-06-15", B082: 4.25, B907: 5};
  if (!scope) return {asset: "bond", source: "fiscal-data", as_of, stale: false, dates: [], universe_size: 1,
    rows: [{...row, symbol: "912810AB0", name: "U.S. Treasury Bond", metrics: {
      ...terms, B009: "Bond", B905: "2026-12-21", B028: 4.25, B039: 7, B902: "2026-11-15", B903: 99, B005: null,
    }}]};
  return {asset: "bond", source: "sec-nport", scope, as_of: "2026-08-31", stale: scope === "HYG", dates: [], universe_size: 2,
    source_url: scope === "LQD" ? filing : "https://www.sec.gov.example.com/Archives/edgar/data/",
    rows: [98, 102].map((value, i) => ({...row, symbol: scope + i, name: "Issuer " + i, metrics: {
      ...terms, B921: value, B928: 0.2, B929: value * 5000, B930: 500000, B927: i ? "CA" : "US", B922: null,
    }}))};
}

it("screens published Treasuries and dated corporate holdings using only public reads", async () => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (url: string, options: RequestInit) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    requests.push(url);
    expect(options.method ?? "GET").toBe("GET");
    expect(new Headers(options.headers).has("Authorization")).toBe(false);
    const query = new URL(url, "https://example.org").searchParams;
    return Response.json(query.get("asset") === "stock" ? published("stock") : bonds(query.get("fund") ?? ""));
  });
  const {rerender} = render(<TabCacheProvider><Screener/></TabCacheProvider>);
  await screen.findByText("ABC");
  click("Stock Screener");
  click("Bonds");
  await screen.findByText("912810AB0");
  expect(screen.getByText("As of · Dec 29, 2026")).toBeVisible();
  expect(screen.getByText(/Treasury Fiscal Data/)).toBeVisible();
  expect(screen.queryByText("Survey")).toBeNull();
  click("Auctions");
  expect(screen.getByText("2026-11-15")).toBeVisible();
  click("Buybacks");
  expect(screen.getByText("2026-12-21")).toBeVisible();
  click("Risk");
  expect(screen.getByText(/Federal Reserve Board/)).toBeVisible();
  click("Add filter");
  fireEvent.change(screen.getByLabelText("Search filters"), {target: {value: "B005"}});
  expect(screen.getByText(/No filters found/)).toBeVisible();
  click("Close");
  click("Bond market");
  expect(screen.queryByText(/iShares/)).toBeNull();
  click(/^LQD holdings/);
  await screen.findByText("LQD0");
  expect(screen.getByText("Holdings · Aug 31, 2026")).toBeVisible();
  expect(screen.getByRole("link", {name: "SEC Form N-PORT"})).toHaveAttribute("href", filing);
  expect(screen.getByText("Value / $100")).toBeVisible();
  expect(screen.queryByText(/^(Survey|Fund YTM|Highest yield|Risk|Call terms)$/)).toBeNull();
  click("Add filter");
  fireEvent.change(screen.getByLabelText("Search filters"), {target: {value: "B922"}});
  expect(screen.getByText(/No filters found/)).toBeVisible();
  click("Close");
  click("Below par");
  expect(screen.queryByText("LQD1")).toBeNull();
  expect(screen.getByText("LQD0")).toBeVisible();
  click("Bond market");
  click(/^HYG holdings/);
  await screen.findByText("HYG1");
  expect(screen.queryByText("LQD0")).toBeNull();
  expect(screen.getByText(/cached snapshot/)).toBeVisible();
  expect(screen.getByText("Holdings · Aug 31, 2026")).toBeVisible();
  expect(screen.queryByRole("link", {name: "SEC Form N-PORT"})).toBeNull();
  click("Exposure");
  expect(screen.getByRole("button", {name: "Issuer country"})).toBeVisible();
  rerender(<TabCacheProvider>{null}</TabCacheProvider>);
  rerender(<TabCacheProvider><Screener/></TabCacheProvider>);
  expect(screen.getByText("HYG1")).toBeVisible();
  click("Refresh");
  await waitFor(() => expect(requests).toEqual([
    "/api/screener?asset=stock", "/api/screener?asset=bond", "/api/screener?asset=bond&fund=LQD",
    "/api/screener?asset=bond&fund=HYG", "/api/screener?asset=bond&fund=HYG",
  ]));
});

it.each([
  {scope: "HYG"}, {source: undefined}, {details: true}, {directory: published("stock").directory},
])("rejects mismatched and local-only published bond data (%j)", async overrides => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    requests.push(url);
    return Response.json(url.endsWith("=stock") ? published("stock") : {...bonds(), ...overrides});
  });
  render(<Screener/>);
  await screen.findByText("ABC");
  click("Stock Screener");
  click("Bonds");
  expect(await screen.findByRole("alert")).toHaveTextContent(/Refresh to retry/);
  expect(screen.queryByText("912810AB0")).toBeNull();
  expect(requests).toEqual(["/api/screener?asset=stock", "/api/screener?asset=bond"]);
});

const overview: ScreenState = {rules: [], period: 3, view: "Overview", sort: defaultSort("etf"), filters: clearFilters};
const beta: ScreenState = {...overview, rules: [{key: "S027", op: "gt", value: 1}]};
function scan(initial: ScreenState, reply: (query: URLSearchParams) => Response) {
  const requests: URL[] = [];
  const data = published("etf");
  vi.stubGlobal("fetch", async (path: string) => {
    const url = new URL(path, "https://example.org");
    requests.push(url);
    return reply(url.searchParams);
  });
  const hook = renderHook((state: ScreenState) => useMarketScan(data, state,
    visibleColumns("etf", state.view, state.rules, "", true), undefined), {initialProps: initial});
  return {...hook, requests};
}
const page = {asset: "etf", as_of, version};

it("combines versioned pages, reports missing values and never starts a provider scan", async () => {
  const {result, requests, rerender} = scan(beta, query => Response.json({
    ...page, fields: query.get("fields")!.split(","), previous: false,
    items: query.has("after") ? {SPY: {metrics: {S027: 1}}} : {QQQ: {metrics: {S027: 1.2}}},
    next: query.has("after") ? null : "QQQ",
  }));
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.rows.map(r => r.symbol)).toEqual(["QQQ"]);
  expect(result.current.missing).toBe(1);
  rerender({...beta, sort: {by: "S027", ascending: false}});
  expect(result.current.pending).toBe(false);
  expect(requests).toHaveLength(2);
  for (const url of requests) {
    expect(url.pathname).toBe("/api/screener/market-cache");
    expect(url.searchParams.get("version")).toBe(version);
    expect(url.searchParams.has("symbols")).toBe(false);
  }
  expect(requests[1].searchParams.get("after")).toBe("QQQ");
});

it("reads displayed columns with no scroll dependency and leaves empty data missing", async () => {
  const {result, requests} = scan({...overview, view: "Fund"}, () =>
    Response.json({...page, items: {}, next: null}));
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.rows).toHaveLength(3);
  expect(result.current.needsVisible).toBe(false);
  expect(requests).toHaveLength(1);
  expect(requests[0].searchParams.get("kind")).toBe("details");
});

it("does not treat a performance series as a complete set of indicators", async () => {
  const {result, rerender, requests} = scan({...overview, view: "Performance", sort: {by: "change", ascending: false}}, query =>
    Response.json({...page, fields: query.get("fields")?.split(","), previous: false, next: null,
      series: query.has("series"), items: {QQQ: {metrics: query.has("series") ? {} : {S027: 1.1},
        history: Array.from({length: 64}, (_, i) => i + 1)}}}));
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.rows[0].change).toBe(6300);
  expect(requests[0].searchParams.get("series")).toBe("true");
  rerender(beta);
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(requests).toHaveLength(2);
  expect(result.current.rows.map(r => r.symbol)).toEqual(["QQQ"]);
});

it.each(["changed version", "repeated cursor"])("discards all pages and stops on a %s", async fault => {
  const {result, requests} = scan(beta, query => Response.json({
    ...page, fields: query.get("fields")!.split(","), previous: false, next: "QQQ",
    items: {QQQ: {metrics: {S027: 2}}}, version: fault === "changed version" && query.has("after") ? "newer" : version,
  }));
  await waitFor(() => expect(result.current.warning).toMatch(/snapshot changed|invalid screener page/i));
  expect(result.current.rows).toHaveLength(0);
  expect(result.current.pending).toBe(false);
  expect(requests).toHaveLength(2);
});

it("reports a failed published read without falling back to the local feeds", async () => {
  const {result, requests} = scan(beta, () =>
    Response.json({detail: "Published data unavailable."}, {status: 503, headers: {"Retry-After": "30"}}));
  await waitFor(() => expect(result.current.warning).toBe("Published data unavailable."));
  expect(result.current.pending).toBe(false);
  expect(requests.map(url => url.pathname)).toEqual(["/api/screener/market-cache"]);
});
