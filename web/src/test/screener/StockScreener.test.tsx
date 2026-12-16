import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "../../App";
import { defaults, matches, sortStocks, stockStatus, type Durability, type Stock } from "../../features/screener/screener";
import { TabCacheProvider } from "../../lib/tabCache";
import StockScreener from "../../features/screener/StockScreener";

const durability: Durability = {
  years: 11, compounder: true, on_sale: true, recent: true, quarter_end: "2026-09-30",
  checks: [{label: "Revenue grew in 8 of 10 years", passed: true, value: "9/10"}],
  sale_checks: [{label: "At least 15% below 52W high", passed: true, value: "−30%"}],
  revenue_years: 9, positive_years: 10, fcf_cagr: 12, median_roic: 19, risks: [],
  pe_rank: 20, yield_rank: 80, median_pe: 17, median_yield: 3.1, observations: 10, annual: [],
};
const stock: Stock = {
  symbol: "ABC", name: "Alpha Group", sector: "Industrials", industry: "Machinery",
  durability,
  price: 98, as_of: "2026-12-11", market_cap: 15e9, sp500: true, nasdaq100: false, earnings: null,
  options: true, avg_200d: 100, high_52w: 140, pe: 10, peer_pe: 20, peer_group: "Machinery",
  pe_count: 4, pe_rank: 25, drawdown: -30, roe: 15, growth: 5, margin: 10, debt_equity: 1.1,
  fcf_yield: 5, profitable_years: 4, quality: 83, valuation: 70, roic: 15, net_leverage: 1.1,
  normal_yield: 5, fair_price: 49, safety_margin: -100, vs_200d: -2, ev_ebitda: 8, peer_ev_ebitda: 12,
  ev_group: "Machinery", historical_ev_ebitda: 10, quality_parts: [], value_parts: [], warnings: [],
  annual: [2022, 2023, 2024, 2025].map(year => ({year, end: year+"-12-31", revenue: 1e10, fcf: 750e6, net_income: 1e9})),
};
const stocks: Stock[] = [
  stock,
  {...stock, symbol: "ZZZ", name: "Zeta Group", price: 140, pe: 40, valuation: 90, fcf_yield: 7, drawdown: -5, nasdaq100: true,
    durability: {...durability, median_roic: 31, on_sale: false,
      sale_checks: [{label: "At least 15% below 52W high", passed: false, value: "−5%"}]}},
  {...stock, symbol: "XYZ", name: "Example", pe: null, growth: null, sector: "Financials", quality: null,
    valuation: null, roic: null, durability: undefined},
];
const snapshot = { stocks, as_of: stock.as_of, total: stocks.length, refreshing: false, completed: 0, warning: null };
const reply = (body: unknown) => Promise.resolve({ok: true, json: async () => body});
function install() {
  const request = vi.fn((path: string) => {
    if (path === "/api/screener") return reply(snapshot);
    if (path.endsWith("/history")) return reply({prices: [], valuations: []});
    if (path === "/api/market/summary") return reply({indicators: [], sectors: [], warnings: []});
    return Promise.resolve({ok: false, json: async () => ({detail: "unavailable"})});
  });
  vi.stubGlobal("fetch", request);
  return request;
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  window.history.replaceState({}, "", "/");
});

it("keeps long-term eligibility separate from the current discount and the legacy scores", () => {
  expect(stocks.filter(s => matches(s, defaults("compounders"))).map(s => s.symbol)).toEqual(["ABC", "ZZZ"]);
  expect(stocks.filter(s => matches(s, defaults("sale"))).map(s => s.symbol)).toEqual(["ABC"]);
  expect(matches({...stock, valuation: null, quality: null}, defaults("compounders"))).toBe(true);
  const cheap = {...stock, durability: {...durability, compounder: false, on_sale: false}, quality: 99, valuation: 99};
  expect(matches(cheap, defaults("compounders"))).toBe(false);
  expect(matches(cheap, defaults("sale"))).toBe(false);
  expect(matches(cheap, defaults("value"))).toBe(true);
  expect(sortStocks(stocks, {key: "median_roic", asc: false}).map(s => s.symbol)).toEqual(["ZZZ", "ABC", "XYZ"]);
});

it("preserves the Deep Value quality and leverage limits and custom filters", () => {
  expect(matches({...stock, valuation: null}, defaults("value"))).toBe(false);
  expect(matches({...stock, pe: null, pe_rank: null, peer_pe: null}, defaults("value"))).toBe(true);
  for (const changes of [{net_leverage: 2.1}, {roic: 9.99}, {roic: null}, {quality: 74}, {profitable_years: 3}]) {
    expect(matches({...stock, ...changes}, defaults("value"))).toBe(false);
  }
  expect(matches({...stock, valuation: 54}, defaults("value"))).toBe(false);
  expect(matches({...stock, safety_margin: null}, {...defaults("custom"), minSafety: "0"})).toBe(false);
  expect(matches(stock, {...defaults("custom"), maxPE: "9"})).toBe(false);
  expect(matches({...stock, drawdown: -19.99}, {...defaults("custom"), minDip: "20"})).toBe(false);
  expect(matches({...stock, options: null}, {...defaults("custom"), options: true})).toBe(false);
  expect(matches({...stock, price: 100.01}, {...defaults("custom"), maxPrice: "100"})).toBe(false);
  expect(matches({...stock, quality: null}, defaults("custom"))).toBe(true);
  expect(sortStocks(stocks, {key: "valuation", asc: false}).map(s => s.symbol)).toEqual(["ZZZ", "ABC", "XYZ"]);
  expect(sortStocks(stocks, {key: "roic", asc: true}).at(-1)?.symbol).toBe("XYZ");
});

it("uses historical percentiles and requires recent, unflagged data for a clean custom screen", () => {
  const steady = {...defaults("custom"), steady: true};
  const flagged = {...stock, durability: {...durability, on_sale: false, risks: ["Revenue growth slowed"]}};
  expect(stockStatus(flagged)).toBe("Review");
  expect(stockStatus(stocks[2])).toBe("Unrated");
  expect(matches(flagged, steady)).toBe(false);
  expect(matches({...stock, durability: {...durability, recent: false}}, steady)).toBe(false);
  expect(matches(stock, steady)).toBe(true);
  const threshold = {...defaults("custom"), maxRank: "20"};
  expect(matches(stock, threshold)).toBe(true);
  expect(matches({...stock, pe_rank: 0, durability: {...durability, pe_rank: null}}, threshold)).toBe(false);
});

function renderScreener() {
  return render(<TabCacheProvider><StockScreener onOptions={vi.fn()}/></TabCacheProvider>);
}

function preset(name: RegExp) {
  return within(screen.getByRole("group", {name: "Screen presets"})).getByRole("button", {name});
}

it("opens on compounders by median ROIC and switches between all five presets locally", async () => {
  const request = install();
  const user = userEvent.setup();
  renderScreener();
  const rows = () => screen.getAllByRole("button", {name: /^View .+ details/}).map(b => b.getAttribute("aria-label"));
  expect(await screen.findByRole("button", {name:"View ZZZ details"})).toBeVisible();
  const presets = within(screen.getByRole("group", {name: "Screen presets"}));
  expect(presets.getAllByRole("button")).toHaveLength(5);
  expect(preset(/Compounders/)).toHaveAttribute("aria-pressed", "true");
  expect(rows()).toEqual(["View ZZZ details", "View ABC details"]);
  expect(screen.getByRole("columnheader", {name: /ROIC/})).toHaveAttribute("aria-sort", "descending");
  await user.click(preset(/On Sale/));
  expect(rows()).toEqual(["View ABC details"]);
  await user.click(preset(/Deep Value/));
  expect(rows()).toEqual(["View ZZZ details", "View ABC details"]);
  await user.click(preset(/Custom/));
  expect(rows()).toHaveLength(3);
  await user.click(preset(/Watchlist/));
  expect(screen.queryByRole("button", {name: /^View .+ details/})).toBeNull();
  expect(request).toHaveBeenCalledOnce();
});

it("sorts, searches, and edits Deep Value thresholds without additional requests", async () => {
  const request = install();
  const user = userEvent.setup();
  renderScreener();
  const first = () => screen.getAllByRole("button", {name: /^View .+ details/})[0];
  await screen.findByRole("button", {name: "View ABC details"});
  await user.click(preset(/Deep Value/));
  await user.click(screen.getByRole("button", {name: "Value"}));
  expect(first()).toHaveTextContent("ABC");
  await user.click(screen.getByRole("button", {name: /Filters/}));
  await user.click(screen.getByRole("checkbox", {name: "Cboe options"}));
  await user.click(screen.getByRole("button", {name: "FCF yield"}));
  expect(screen.getByRole("columnheader", {name: "FCF yield"})).toHaveAttribute("aria-sort", "descending");
  expect(first()).toHaveTextContent("ZZZ");
  expect(screen.getByText("7.00%")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Max price ($)"), {target:{value:"100"}});
  expect(screen.queryByText("ZZZ")).toBeNull();
  expect(first()).toHaveTextContent("ABC");
  fireEvent.change(screen.getByLabelText("Max price ($)"), {target:{value:"50"}});
  expect(screen.getByText("No matches for this screen")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Clear criteria"}));
  await user.click(screen.getByRole("combobox", {name: "Sector"}));
  await user.click(screen.getByRole("option", {name: "Financials"}));
  expect(first()).toHaveTextContent("XYZ");
  await user.click(screen.getByRole("combobox", {name: "Sector"}));
  await user.click(screen.getByRole("option", {name: "All sectors"}));
  await user.click(screen.getByRole("combobox", {name: "Index"}));
  await user.click(screen.getByRole("option", {name: "Nasdaq-100"}));
  expect(first()).toHaveTextContent("ZZZ");
  await user.type(screen.getByRole("searchbox"), "example");
  await user.click(screen.getByRole("button", {name:"Search all stocks"}));
  expect(first()).toHaveTextContent("XYZ");
  expect(request).toHaveBeenCalledTimes(1);
});

it("adds a stock outside the default screen from an empty Watchlist and persists removal after reload", async () => {
  const request = install();
  const user = userEvent.setup();
  const first = renderScreener();
  await screen.findByRole("button", {name: "View ABC details"});
  await user.click(preset(/Watchlist/));
  const search = screen.getByRole("searchbox", {name: "Search all stocks to add"});
  await user.type(search, "example");
  await user.click(screen.getByRole("button", {name: "Add XYZ to watchlist"}));
  expect(screen.queryByRole("dialog")).toBeNull();
  await user.clear(search);
  expect(screen.getByRole("button", {name: "View XYZ details"})).toBeVisible();
  expect(screen.queryByRole("button", {name: "View ABC details"})).toBeNull();
  expect(request).toHaveBeenCalledOnce();
  first.unmount();

  const second = renderScreener();
  await screen.findByRole("button", {name: "View ABC details"});
  await user.type(screen.getByRole("searchbox"), "abc");
  await user.click(preset(/Watchlist/));
  expect(screen.getByRole("searchbox")).toHaveValue("");
  await user.click(screen.getByRole("button", {name: "Remove XYZ from watchlist"}));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", {name: "View XYZ details"})).toBeNull();
  second.unmount();

  renderScreener();
  await screen.findByRole("button", {name: "View ABC details"});
  await user.click(preset(/Watchlist/));
  expect(screen.queryByRole("button", {name: /^View .+ details/})).toBeNull();
  expect(request).toHaveBeenCalledTimes(3);
});

it("syncs the watchlist star between the row and dialog without reloading the chart", async () => {
  const request = install();
  const user = userEvent.setup();
  renderScreener();
  await user.click(await screen.findByRole("button", {name: "Add ABC to watchlist"}));
  expect(screen.queryByRole("dialog")).toBeNull();
  request.mockReturnValueOnce(reply({
    prices: [{date: "2026-12-10", value: 97}, {date: stock.as_of, value: stock.price}], valuations: [],
  }));
  await user.click(screen.getByRole("button", {name: "View ABC details"}));
  const dialog = within(screen.getByRole("dialog"));
  const chart = await dialog.findByRole("region", {name: "ABC price history"});
  const remove = () => dialog.getByRole("button", {name: "Remove ABC from watchlist", pressed: true});
  await user.click(remove());
  await user.click(dialog.getByRole("button", {name: "Add ABC to watchlist", pressed: false}));
  await user.click(remove());
  expect(chart).toBeVisible();
  await user.click(dialog.getByRole("button", {name: "Close stock details"}));
  expect(screen.getByRole("button", {name: "Add ABC to watchlist"})).toBeVisible();
  expect(request.mock.calls.map(([path]) => path)).toEqual(["/api/screener", "/api/screener/ABC/history"]);
});

it("links the price and details to the same TradingView chart without opening details on a price click", async () => {
  const rows = [{...stock, symbol: "BRK-B", exchange: "NYSE"}, stock];
  const request = install().mockReturnValueOnce(reply({...snapshot, stocks: rows, total: rows.length}));
  const user = userEvent.setup();
  renderScreener();
  const chart = "https://www.tradingview.com/chart/?symbol=NYSE%3ABRK.B";
  const price = await screen.findByRole("link", {name: /View BRK-B on TradingView/});
  expect(screen.getByRole("button", {name: "Refresh stock screener"})).toBeVisible();
  expect(screen.getByRole("link", {name: /View ABC on TradingView/})).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=ABC");
  expect(price).toHaveTextContent("$98.00");
  expect(price).toHaveAttribute("href", chart);
  expect(price).toHaveAttribute("target", "_blank");
  await user.click(price);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(request).toHaveBeenCalledOnce();

  await user.click(screen.getByRole("button", {name: "View BRK-B details"}));
  const detail = within(screen.getByRole("dialog"));
  const link = detail.getByRole("link", {name: "TradingView"});
  expect(link).toHaveAttribute("href", chart);
  expect(link).toHaveAttribute("target", "_blank");
  expect(detail.getByRole("link", {name: "Yahoo Finance"})).toHaveAttribute("href", "https://finance.yahoo.com/quote/BRK-B/");
});

it("opens a screened stock in Options and restores the cached filter on return", async () => {
  const request = install();
  const user = userEvent.setup();
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  const stockButton = await screen.findByRole("button", {name: "View ABC details"});
  expect(request).toHaveBeenCalledTimes(1);
  await user.type(screen.getByRole("searchbox"), "ABC");
  await user.click(stockButton);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", {name: "Open in Options"}));
  expect(screen.getByLabelText("Stock or ETF ticker")).toHaveValue("ABC");
  expect(window.location.search).toBe("?view=options&symbol=ABC");
  expect(request.mock.calls.some(([path]) => path.startsWith("/api/puts/ABC"))).toBe(true);
  await user.click(screen.getByRole("link", {name:"Screener"}));
  expect(await screen.findByRole("searchbox")).toHaveValue("ABC");
  expect(request.mock.calls.filter(([path]) => path === "/api/screener")).toHaveLength(1);
});
