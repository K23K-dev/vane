import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ListingLogo } from "../features/screener/ListingLogo";
import { scanPlan } from "../features/screener/useMarketScan";
import { clearFilters, defaultSort, measure, screenStocks, visibleColumns,
  type ScreenState, type Snapshot } from "../features/screener/screen";
import App from "../App";

const dates = Array.from({length: 127}, (_, i) =>
  new Date(Date.UTC(2026, 11, 28 - 126 + i)).toISOString().slice(0, 10));
const bulk = ["S005", "S038", "S041", "S043", "S046", "S108", "S162", "S259", "S018", "S001"];
const directory: Snapshot = {
  asset: "stock", as_of: "2026-12-28", dates, universe_size: 101, stale: false,
  directory: {exchanges: {NYSE:51, NASDAQ:50}, as_of: "2026-12-29", priced:101, intraday:false, bulk},
  rows: Array.from({length:101}, (_,i) => ({
    symbol: i === 100 ? "F" : "SYM" + i, name: i === 100 ? "Ford" : "Fundamentals " + i,
    listed_symbol: i === 99 ? "BLD.B" : undefined, sector: "Other",
    // Keep Ford last under both descending price and market-cap sorts.
    metrics: {S005: i%2 ? "NASDAQ" : "NYSE", S162:1000-i}, price:i === 100 ? 19.7 : i+20,
    pe:null, eps_growth:null, history:[],
  })),
};
const initial: ScreenState = {rules:[], filters:clearFilters, period:3, sort:defaultSort("stock"), view:"Overview"};
const overview = visibleColumns("stock", "Overview", [], "", true);

it("uses all eligible rows for base filters and prioritizes exact matches", () => {
  const stocks = measure(directory, 3, []);
  const results = (search: string) => screenStocks(stocks, {...clearFilters, search}, initial.sort);
  expect(results("F")[0].symbol).toBe("F");
  expect(results("BLD.B")[0].symbol).toBe("SYM99");
  expect(results("")).toHaveLength(101);
  expect(screenStocks(stocks,clearFilters,initial.sort,[{key:"S005",op:"eq",value:0,choices:["NYSE"]}])).toHaveLength(51);
  expect(scanPlan(directory, initial, overview, ["SYM1"])).toEqual([]);
});

it("scans every eligible symbol for advanced conditions, independently of the visible rows", () => {
  const filtered: ScreenState = {...initial,rules:[
    {key:"S005",op:"eq",value:0,choices:["NYSE"]}, {key:"S096",op:"gt",value:50},
  ]};
  const [job] = scanPlan(directory, filtered, overview, ["SYM1"]);
  expect(job.symbols).toHaveLength(51);
  expect(job.kind).toBe("history");
  expect(job.symbols).toContain("F");
  expect(job.symbols).not.toContain("SYM1");
  const [shown] = scanPlan(directory, initial, [...overview,"S126"], ["SYM99"]);
  expect(shown).toEqual({kind:"details",visibleOnly:true,symbols:["SYM99"], required:["S126"], filtersRows:false});
  const [cross] = scanPlan(directory, {...initial, rules:[{key:"S038",op:"up",value:20}]}, overview, []);
  expect(cross.symbols).toHaveLength(101);
});

const rowHeight = 46, headerHeight = 52;
function mockTableLayout(width = 1180) {
  // jsdom has no layout. Include spacers in the scroll range just as a browser does.
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(10 * rowHeight);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(width);
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(rowHeight);
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function(this: Element) {
    return [...this.querySelectorAll<HTMLTableRowElement>("tbody tr")].reduce(
      (height, tr) => height + (parseFloat(tr.style.height) || tr.offsetHeight), headerHeight);
  });
}

it("keeps prices aligned beside names when a wide table switches to fewer metrics", async () => {
  mockTableLayout(1800);
  vi.stubGlobal("fetch", async (url: string) => Response.json(url.includes("treasury") ? {rates: []} : directory));
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  const table = await screen.findByRole("table", {name: "Stock screener results"}, {timeout: 5000});
  for (const view of ["Overview", "Technicals", "Performance"]) {
    fireEvent.click(screen.getByRole("button", {name: view}));
    const widths = Array.from(table.querySelectorAll("thead th"), el => parseFloat((el as HTMLElement).style.width));
    expect(widths.slice(0, 2)).toEqual([328, 122]);
    expect(widths.reduce((total, w) => total + w, 0)).toBeCloseTo(1800);
  }
});

const clickButton = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", {name}));
function applyPrePrice() {
  clickButton("Add filter");
  fireEvent.change(screen.getByRole("searchbox", {name: "Search filters"}), {target:{value:"Pre-market price"}});
  clickButton(/^Pre-market price/);
  fireEvent.change(screen.getByRole("spinbutton", {name:"Value"}), {target:{value:"1"}});
  clickButton("Apply");
}

it.each(["stock", "etf"])("excludes unpriced %s listings before search and scans, then readmits them on refresh", async asset => {
  mockTableLayout();
  const requested: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    const params = new URL(url, "http://localhost").searchParams;
    const kind = params.get("asset") ?? "stock";
    if (url.includes("market-page")) {
      const symbols = params.get("symbols")!.split(",");
      requested.push(...symbols);
      return Response.json({asset:kind, as_of:directory.as_of,
        items:Object.fromEntries(symbols.map(s => [s, {metrics:{S064: 21}}]))});
    }
    const refresh = params.has("refresh");
    const rows = [0.01, refresh ? 12 : null, 0].map((price,i) => ({...directory.rows[i], price}));
    return Response.json({...directory, asset:kind, rows, universe_size:3,
      directory: {...directory.directory, priced:refresh ? 2 : 1, bulk:[...bulk,"E007","E107","E109","E113"]}});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  if (asset === "etf") {
    clickButton("Stock Screener");
    clickButton("ETFs");
    await screen.findByRole("table", {name:"ETF screener results"});
  }
  expect(screen.getByRole("table")).toHaveAttribute("aria-rowcount", "2");
  expect(screen.queryByText(/priced/i)).toBeNull();
  const search = screen.getByRole("searchbox", {name:"Search symbols"});
  fireEvent.change(search, {target:{value:"SYM1"}});
  expect(screen.queryByText("SYM1")).toBeNull();
  fireEvent.change(search, {target:{value:""}});
  applyPrePrice();
  await screen.findByText("SYM0");
  expect(requested).toEqual(["SYM0"]);
  expect(screen.queryByText(/missing data/i)).toBeNull();
  clickButton("Reset");
  clickButton("Refresh");
  expect(await screen.findByText("SYM1")).toBeVisible();
  expect(screen.queryByText("SYM2")).toBeNull();
});

it("only counts checked matches with missing values after the current search finishes", async () => {
  mockTableLayout();
  let finish!: () => void;
  const pending = new Promise<void>(resolve => {finish = resolve;});
  const requested: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates:[]});
    if (!url.includes("market-page")) return Response.json(directory);
    const symbol = new URL(url, "http://localhost").searchParams.get("symbols")!;
    requested.push(symbol);
    await pending;
    return Response.json({asset:"stock",as_of:directory.as_of,
      items:{[symbol]:{metrics:symbol === "F" ? {S064:19.7} : {}}}});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  const search = await screen.findByRole("searchbox", {name:"Search symbols"});
  fireEvent.change(search, {target:{value:"Ford"}});
  applyPrePrice();
  expect(screen.queryByText(/missing data/i)).toBeNull();
  await waitFor(() => expect(requested).toEqual(["F"]));
  expect(screen.queryByText(/missing data/i)).toBeNull();
  finish();
  expect(await screen.findByText("Ford")).toBeVisible();
  expect(screen.queryByText(/missing data/i)).toBeNull();
  fireEvent.change(search, {target:{value:"BLD.B"}});
  expect(screen.queryByText(/missing data/i)).toBeNull();
  expect(await screen.findByText("1 missing data")).toBeVisible();
  expect(requested).toEqual(["F","SYM99"]);
});

it("retries only omitted symbols and flags a partial scan without claiming they lack the metric", async () => {
  mockTableLayout();
  const requested: string[][] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates:[]});
    if (!url.includes("market-page")) return Response.json({...directory, universe_size:3, rows:directory.rows.slice(0,3)});
    const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
    requested.push(symbols);
    const symbol = symbols[0];
    return Response.json({asset:"stock",as_of:directory.as_of,items:{[symbol]:{metrics:{S064:25}}}});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  applyPrePrice();
  expect(await screen.findByRole("alert")).toHaveTextContent("Partial results");
  expect(requested).toEqual([["SYM0","SYM1","SYM2"],["SYM1","SYM2"]]);
  expect(screen.queryByText(/missing data/i)).toBeNull();
  fireEvent.change(screen.getByRole("searchbox", {name:"Search symbols"}), {target:{value:"SYM2"}});
  expect(await screen.findByText("SYM2")).toBeVisible();
  expect(requested.at(-1)).toEqual(["SYM2"]);
  expect(screen.queryByRole("alert")).toBeNull();
});

async function approachEnd(viewport: HTMLElement, expected: number) {
  const scrollTop = viewport.scrollHeight - viewport.clientHeight - 2 * rowHeight;
  fireEvent.scroll(viewport, {target: {scrollTop}});
  await waitFor(() => expect(viewport.scrollHeight).toBe(headerHeight + expected * rowHeight));
  expect(viewport.scrollTop).toBe(scrollTop);
}

it("extends the scroll range from 50 to 100 and then to the last match without jumping", async () => {
  mockTableLayout();
  const request = vi.fn(async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates:[]});
    if (url.includes("market-page")) return Response.json({asset:"stock",as_of:directory.as_of,
      items:{F:{metrics:{S096:42.43,S038:19.7},history:[]}}});
    return Response.json(directory);
  });
  vi.stubGlobal("fetch", request);
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  const search = await screen.findByRole("searchbox", {name:"Search symbols"}, {timeout:5000});
  const viewport = screen.getByRole("region", {name: "Stock screener results"});
  const table = screen.getByRole("table");
  expect(table).toHaveAttribute("aria-rowcount", "102");
  expect(table.querySelector("thead")).toHaveTextContent("101");
  expect(screen.queryByRole("button", {name: /^(Next|Previous)$/})).toBeNull();
  expect(screen.queryByText("101 stocks · NYSE + Nasdaq")).toBeNull();
  expect(document.querySelector(".tv-status")).toBeNull();
  expect(viewport.scrollHeight).toBe(headerHeight + 50 * rowHeight);
  fireEvent.scroll(viewport, {target: {scrollTop: 20 * rowHeight}});
  expect(viewport.scrollHeight).toBe(headerHeight + 50 * rowHeight);
  await approachEnd(viewport, 100);
  expect(screen.getByText("SYM49")).toBeVisible();
  expect(screen.getByText("SYM50")).toBeVisible();
  fireEvent.scroll(viewport, {target: {scrollTop: 0}});
  expect(viewport.scrollHeight).toBe(headerHeight + 100 * rowHeight);
  expect(screen.queryByText("Ford")).toBeNull();
  await approachEnd(viewport, 101);
  expect(await screen.findByText("Ford")).toBeVisible();
  expect(screen.getByText("Ford").closest("tr")).toHaveAttribute("aria-rowindex", "102");
  expect(screen.queryByText("SYM0")).toBeNull();
  expect(table.querySelectorAll("tbody tr").length).toBeLessThan(40);
  fireEvent.click(screen.getByRole("button", {name: "Mkt cap"}));
  expect(viewport.scrollTop).toBe(0);
  fireEvent.scroll(viewport);
  expect(viewport.scrollHeight).toBe(headerHeight + 50 * rowHeight);
  expect(screen.getByText("Ford").closest("tr")).toHaveAttribute("aria-rowindex", "2");
  fireEvent.click(screen.getByRole("button", {name: "Mkt cap"}));
  expect(screen.queryByText("Ford")).toBeNull();
  await approachEnd(viewport, 100);
  fireEvent.change(search, {target:{value:"Ford"}});
  expect(viewport.scrollTop).toBe(0);
  fireEvent.scroll(viewport);
  expect(screen.getByRole("link", {name: "F Ford"})).toBeVisible();
  expect(table).toHaveAttribute("aria-rowcount", "2");
  fireEvent.change(search, {target:{value:""}});
  expect(viewport.scrollHeight).toBe(headerHeight + 50 * rowHeight);
  fireEvent.change(search, {target:{value:"Ford"}});
  expect(screen.getByRole("link", {name: "F Ford"})).toBeVisible();
  expect(request.mock.calls.filter(([url])=>url.includes("market-page"))).toHaveLength(0);
  fireEvent.click(screen.getByRole("button",{name:"Technicals"}));
  await waitFor(()=>expect(screen.getByText("42.43")).toBeVisible(), {timeout:3000});
  expect(request.mock.calls.filter(([url])=>url.includes("market-page"))[0][0]).toContain("symbols=F");
});

it("requests display-only indicators for the scrolled rows and reuses them on return", async () => {
  mockTableLayout();
  const requested: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates:[]});
    if (!url.includes("market-page")) return Response.json(directory);
    const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
    requested.push(...symbols);
    return Response.json({asset: "stock", as_of: directory.as_of,
      items: Object.fromEntries(symbols.map(symbol => [symbol, {metrics: {S096: symbol === "F" ? 29.45 : 52}}]))});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  const viewport = await screen.findByRole("region", {name: "Stock screener results"});
  fireEvent.click(screen.getByRole("button", {name: "Technicals"}));
  await waitFor(() => expect(requested).toContain("SYM99"));
  expect(requested).not.toContain("F");
  await approachEnd(viewport, 100);
  await approachEnd(viewport, 101);
  expect(await screen.findByText("29.45", {}, {timeout: 3000})).toBeVisible();
  expect(requested).not.toContain("SYM25");
  fireEvent.scroll(viewport, {target: {scrollTop: 0}});
  expect((await screen.findAllByText("52.00"))[0]).toBeVisible();
  await approachEnd(viewport, 101);
  expect(await screen.findByText("29.45")).toBeVisible();
  expect(requested.filter(s => s === "F")).toHaveLength(1);
});

it("fills display-only columns without a scan counter or pause button", async () => {
  mockTableLayout();
  let finish!: () => void;
  const pending = new Promise<void>(resolve => {finish = resolve;});
  const details = vi.fn(async (url: string) => {
    const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
    await pending;
    return Response.json({asset: "stock", as_of: directory.as_of,
      items: Object.fromEntries(symbols.map(symbol => [symbol, {metrics: {S168: 34.56}}]))});
  });
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    return url.includes("market-page") ? details(url) : Response.json(directory);
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByRole("region", {name: "Stock screener results"});
  fireEvent.click(screen.getByRole("button", {name: "Valuation"}));
  await waitFor(() => expect(details).toHaveBeenCalled());
  expect(screen.queryByText(/Checking details/)).toBeNull();
  expect(screen.queryByRole("button", {name: "Pause"})).toBeNull();
  finish();
  expect((await screen.findAllByText(/34\.56/))[0]).toBeVisible();
});

it("rejects wide wordmarks, keeps the monogram, and uses a sponsor mark for ETFs", () => {
  const test = render(<ListingLogo etf={false} symbol="TEST" name="Example"/>);
  const img = () => test.container.querySelector("img")!;
  Object.defineProperties(img(), {naturalWidth:{value:350}, naturalHeight:{value:48}});
  fireEvent.load(img());
  expect(img().src).toMatch(/image-stock\/TEST.png/);
  fireEvent.error(img());
  expect(screen.getByText("TE")).toBeVisible();
  test.rerender(<ListingLogo etf symbol="VOO" name="Vanguard S&P 500 ETF"/>);
  expect(img().src).toContain("vanguard.com");
  Object.defineProperties(img(), {naturalWidth:{value:150}, naturalHeight:{value:150}});
  fireEvent.load(img());
  expect(test.container.querySelector("[data-loaded=true]")).toBeTruthy();
})

async function screenPreMarketPair(missing: "intraday" | "profile") {
  mockTableLayout();
  const requested: string[][] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    if (!url.includes("market-page")) return Response.json({...directory, universe_size: 2,
      directory: {...directory.directory, priced: 2}, rows: directory.rows.slice(0, 2)});
    const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
    requested.push(symbols);
    const items = Object.fromEntries(symbols.map(symbol => [symbol, symbol === "SYM0"
      ? {metrics: {S064: 22.5}, missing: missing === "profile" ? ["profile"] : []}
      : {metrics: {}, missing: [missing]}]));
    return Response.json({asset: "stock", as_of: directory.as_of, items});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  applyPrePrice();
  return requested;
}

it("retries an intraday failure once and reports partial results without counting an unchecked price", async () => {
  const requested = await screenPreMarketPair("intraday");
  expect(await screen.findByRole("alert")).toHaveTextContent(/partial results/i);
  expect(requested).toEqual([["SYM0", "SYM1"], ["SYM1"]]);
  expect(screen.getByText("$22.50")).toBeVisible();
  expect(screen.queryByText(/missing data/i)).toBeNull();
});

it("uses completed intraday checks even when the unrelated profile request failed", async () => {
  const requested = await screenPreMarketPair("profile");
  expect(await screen.findByText("1 missing data")).toBeVisible();
  expect(requested).toEqual([["SYM0", "SYM1"]]);
  expect(screen.getByText("$22.50")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("does not count an interrupted index detail request as a missing pre-market price", async () => {
  mockTableLayout();
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    if (url.includes("/universe?")) return Response.json({symbols: ["F"]});
    if (url.includes("/details?")) return Response.json({detail: "Feed offline"}, {status: 503});
    if (url.includes("symbols=F")) return Response.json({...directory, directory: undefined, details: true,
      universe_size: 1, rows: [directory.rows.at(-1)]});
    return Response.json(directory);
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  clickButton("Market");
  clickButton("Nasdaq-100");
  await screen.findByText("Ford");
  expect(await screen.findByText(/secondary data was unavailable|partial results/i)).toBeVisible();
  applyPrePrice();
  expect(screen.queryByText(/missing data/i)).toBeNull();
});

function prePricePage(symbols: string[], price = 20) {
  return Response.json({asset: "stock", as_of: directory.as_of,
    items: Object.fromEntries(symbols.map(symbol => [symbol, {metrics: {S064: price}}]))});
}

function expectStockMatches(count: number) {
  const table = screen.getByRole("table", {name: "Stock screener results"});
  expect(table.querySelector("thead b")).toHaveTextContent(String(count));
  expect(table).toHaveAttribute("aria-rowcount", String(count + 1));
}

it("stops a cold scan after the first page of matches and only resumes near the end", async () => {
  mockTableLayout();
  const requested: string[] = [];
  let finish!: () => void;
  const pending = new Promise<void>(resolve => {finish = resolve;});
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    const params = new URL(url, "http://localhost").searchParams;
    if (url.includes("market-page")) {
      const symbols = params.get("symbols")!.split(",");
      requested.push(...symbols);
      await pending;
      return prePricePage(symbols);
    }
    if (params.get("asset") === "etf") return Response.json({...directory, asset: "etf",
      directory: {...directory.directory, bulk: [...bulk, "E007", "E107", "E109", "E113"]}});
    return Response.json(directory);
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  applyPrePrice();
  await waitFor(() => expect(requested.length).toBeGreaterThan(0));
  expect(screen.queryByText(/Screening ·/)).toBeNull();
  expect(screen.queryByRole("button", {name: "Pause"})).toBeNull();
  finish();

  const viewport = await screen.findByRole("region", {name: "Stock screener results"});
  await waitFor(() => expect(viewport.scrollHeight).toBe(headerHeight + 50 * rowHeight));
  const firstPage = requested.length;
  expect(firstPage).toBeGreaterThanOrEqual(50);
  expect(firstPage).toBeLessThanOrEqual(60);
  expectStockMatches(firstPage);
  fireEvent.scroll(viewport, {target: {scrollTop: 20 * rowHeight}});
  expect(requested).toHaveLength(firstPage);
  await approachEnd(viewport, 100);
  expectStockMatches(requested.length);
  await approachEnd(viewport, 101);
  expect(await screen.findByText("Ford")).toBeVisible();
  expectStockMatches(101);
  expect(new Set(requested)).toEqual(new Set(directory.rows.map(row => row.symbol)));
  expect(requested).toHaveLength(101);

  clickButton("Reset");
  applyPrePrice();
  expectStockMatches(101);
  clickButton("Stock Screener");
  clickButton("ETFs");
  await screen.findByRole("table", {name: "ETF screener results"});
  clickButton("ETF Screener");
  clickButton("Stocks");
  expectStockMatches(101);
  expect(screen.getByText("SYM1").closest("tr")).toHaveTextContent("$20.00");
  expect(requested).toHaveLength(101);
});

it("shows all matches from the same-date indexed cache without requesting market pages", async () => {
  mockTableLayout();
  const cached: string[] = [], pages: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    if (url.includes("/api/screener/market-cache?")) {
      const params = new URL(url, "http://localhost").searchParams;
      const details = params.get("kind") === "details";
      if (details) cached.push(params.get("as_of")!);
      return prePricePage(details ? directory.rows.map(row => row.symbol) : []);
    }
    if (url.includes("market-page")) {
      pages.push(url);
      return prePricePage([]);
    }
    return Response.json({...directory, directory: {...directory.directory, indexed: true}});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  applyPrePrice();
  await waitFor(() => expectStockMatches(101));
  expect(screen.getByText("SYM1").closest("tr")).toHaveTextContent("$20.00");
  expect(cached).toEqual([directory.as_of]);
  expect(pages).toEqual([]);
});

it("stops after 120 nonmatches until Check all listings is chosen in the empty state", async () => {
  mockTableLayout();
  const rows = Array.from({length: 300}, (_, i) => ({...directory.rows[0],
    symbol: "SYM" + i, name: "Listing " + i, metrics: {S005: "NYSE", S162: 300 - i}}));
  const requested: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    if (!url.includes("market-page")) return Response.json({...directory, rows, universe_size: rows.length,
      directory: {...directory.directory, exchanges: {NYSE: rows.length}, priced: rows.length}});
    const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
    requested.push(...symbols);
    return prePricePage(symbols, 0.5);
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  applyPrePrice();
  const checkAll = await screen.findByRole("button", {name: "Check all listings"}, {timeout: 3000});
  expect(requested).toEqual(rows.slice(0, 120).map(row => row.symbol));
  expect(screen.getByText(/No matches in the loaded rows/)).toBeVisible();
  expect(screen.queryByText(/missing data/i)).toBeNull();
  fireEvent.click(checkAll);
  expect(await screen.findByText("No stocks match these filters.", {}, {timeout: 3000})).toBeVisible();
  expect(requested).toEqual(rows.map(row => row.symbol));
  expect(screen.queryByRole("button", {name: "Check all listings"})).toBeNull();
  expectStockMatches(0);
}, 10000);

it("ranks only restored RSI values until Check all listings is chosen in Table settings", async () => {
  mockTableLayout();
  const restored = directory.rows.slice(10, 60).map(row => row.symbol);
  const requested: string[] = [];
  const page = (symbols: string[]) => Response.json({asset: "stock", as_of: directory.as_of,
    items: Object.fromEntries(symbols.map(symbol => [symbol,
      {metrics: {S096: symbol === "F" ? 98 : symbol === "SYM59" ? 75 : 32}}]))});
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("treasury")) return Response.json({rates: []});
    if (url.includes("market-cache")) return page(restored);
    if (url.includes("market-page")) {
      const symbols = new URL(url, "http://localhost").searchParams.get("symbols")!.split(",");
      requested.push(...symbols);
      return page(symbols);
    }
    return Response.json({...directory, directory: {...directory.directory, indexed: true}});
  });
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  await screen.findByText("SYM0");
  clickButton("Technicals");
  clickButton("RSI 14");
  expect(await screen.findByText("50 loaded")).toBeVisible();
  expectStockMatches(50);
  expect(screen.getByText("SYM59").closest("tr")).toHaveAttribute("aria-rowindex", "2");
  expect(screen.queryByText("SYM0")).toBeNull();
  expect(requested).toEqual([]);
  clickButton("Table settings");
  clickButton("Check all listings");
  expect((await screen.findByText("Ford")).closest("tr")).toHaveAttribute("aria-rowindex", "2");
  expectStockMatches(101);
  expect(screen.getByRole("table").querySelector("thead b")).toHaveTextContent(/^101$/);
  expect(requested).toEqual(directory.rows.map(row => row.symbol).filter(symbol => !restored.includes(symbol)));
});
