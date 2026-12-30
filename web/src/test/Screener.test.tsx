import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import App from "../App";

const dates = Array.from({length: 127}, (_, i) => new Date(Date.UTC(2026, 11, 28 - 126 + i)).toISOString().slice(0, 10));
const snapshot = {
  asset: "stock",
  as_of: dates.at(-1), dates, universe_size: 2, stale: false,
  rows: [
    {symbol: "JPM", name: "JPMorgan Chase", sector: "Financials", price: 110, pe: 15, eps_growth: null,
      metrics: {S018: "Financials", S096: 47.23, "S097.200": 115, S043: null,
        S041: 1.25}, history: dates.map((_, i) => i < 126 ? 100 : 110)},
    {symbol: "AAPL", name: "Apple", sector: "Technology", price: 120, pe: 30, eps_growth: .12,
      metrics: {S018: "Technology", S096: 66.23, "S097.200": 111, S043: 1.25}, history: dates.map((_, i) => i < 100 ? 100 : 120)},
  ],
};

const markets = ["stock", "etf"] as const;
async function openScreener(asset: typeof markets[number] = "stock") {
  const user = userEvent.setup();
  const request = vi.fn(async (_url: string) => Response.json(snapshot));
  vi.stubGlobal("fetch", async (url: string) =>
    url.startsWith("/api/backtest/rates/treasury") ? Response.json({rates: []}) : request(url));
  window.history.replaceState({}, "", "/?view=screener");
  render(<App/>);
  // The first render imports the lazy route while Vitest may be transforming other suites.
  await screen.findByText("AAPL", {}, {timeout: 4000});
  if (asset === "etf") {
    request.mockResolvedValueOnce(Response.json({...snapshot, asset, universe_size: 1,
      rows: [{...snapshot.rows[0], symbol: "SPY", name: "SPDR"}]}));
    await user.click(button("Stock Screener"));
    await user.click(button("ETFs"));
    expect(await screen.findByText("SPY")).toBeVisible();
  }
  return {user, request};
}

it("opens the screener directly and re-ranks the same prices when the window changes", async () => {
  const {user, request} = await openScreener();
  expect(screen.getByRole("link", {name: "Screener", current: "page"})).toBeVisible();
  expect(screen.getByRole("heading", {name: "Stock Screener"})).toBeVisible();
  await user.click(button("Performance"));
  const first = () => within(screen.getByRole("table")).getAllByRole("link")[0];
  expect(first()).toHaveAccessibleName("AAPL Apple");
  await user.click(screen.getByRole("button", {name: "1M"}));
  expect(first()).toHaveAccessibleName("JPM JPMorgan Chase");
  expect(request.mock.calls.map(([url]) => url)).toEqual(["/api/screener"]);
});

it("reserves space for a large price and USD before that listing scrolls into view", async () => {
  const {user, request} = await openScreener();
  const priceWidth = () => parseFloat(screen.getByRole("table").querySelector<HTMLElement>('th[data-column="price"]')!.style.width);
  expect(priceWidth()).toBe(122);
  const rows = Array.from({length: 51}, (_, i) => ({...snapshot.rows[0], symbol: "SYM" + i,
    price: i === 50 ? 884805 : 110, metrics: {S162: 1000 - i}}));
  request.mockResolvedValueOnce(Response.json({...snapshot, rows, universe_size: rows.length}));
  await user.click(button("Refresh"));
  await screen.findByText("SYM0");
  expect(screen.queryByText("SYM50")).toBeNull();
  const expanded = priceWidth();
  expect(expanded).toBeGreaterThanOrEqual(126);
  await user.click(button("Performance"));
  expect(priceWidth()).toBe(expanded);
  fireEvent.change(screen.getByRole("searchbox", {name: "Search symbols"}), {target: {value: "SYM50"}});
  expect(screen.getByRole("cell", {name: "884,805.00 USD"})).toBeVisible();
  expect(priceWidth()).toBe(expanded);
});

it("combines sector and company search, then clears both filters", async () => {
  const {user} = await openScreener();
  const sector = await pick(user, "S018", "Sector");
  await user.click(sector.getByRole("checkbox", {name: "Technology"}));
  await user.click(button("Apply"));
  expect(screen.getByText("AAPL")).toBeVisible();
  expect(screen.queryByText("JPM")).toBeNull();
  await user.type(screen.getByRole("searchbox",{name:"Search symbols"}), "chase");
  expect(screen.queryByText("AAPL")).toBeNull();
  expect(screen.queryByText("JPM")).toBeNull();
  await user.click(screen.getByRole("button", {name: "Reset"}));
  expect(screen.getByText("AAPL")).toBeVisible();
  expect(screen.getByText("JPM")).toBeVisible();
});

it("links tickers to their charts without stars or a watchlist and preserves legacy storage", async () => {
  const legacy = "vane.screener.saved.v1";
  localStorage.setItem(legacy, '["AAPL"]');
  await openScreener();
  expect(screen.queryByRole("button", {name: /Watchlist|Starred/})).toBeNull();
  const table = within(screen.getByRole("table"));
  for (const row of table.getAllByRole("rowheader")) {
    expect(within(row).queryByRole("button")).toBeNull();
  }
  const chart = table.getByRole("link", {name: "AAPL Apple"});
  expect(chart).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=AAPL");
  expect(chart).toHaveAttribute("target", "_blank");
  expect(table.getByText("JPM")).toBeVisible();
  expect(localStorage.getItem(legacy)).toBe('["AAPL"]');
});

it("keeps the last snapshot visible when refresh fails", async () => {
  const {user, request} = await openScreener();
  request.mockResolvedValueOnce(Response.json({detail: "Feed offline"}, {status: 503}));
  await user.click(screen.getByRole("button", {name: "Refresh"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("Feed offline");
  expect(request.mock.calls.map(([url]) => url)).toEqual(["/api/screener", "/api/screener?refresh=true"]);
  expect(screen.getByText("AAPL")).toBeVisible();
});

type User = ReturnType<typeof userEvent.setup>;
const button = (name: string | RegExp) => screen.getByRole("button", {name});
async function pick(user: User, search: string, name: string | RegExp) {
  await user.click(button("Add filter"));
  const modal = within(screen.getByRole("dialog"));
  await user.type(modal.getByRole("searchbox"), search);
  await user.click(modal.getByRole("button", {name}));
  return modal;
}

async function checkPickers(user: User, removed: string[], kept: string[]) {
  for (const trigger of ["Add filter", "Add column"]) {
    await user.click(button(trigger));
    const picker = within(screen.getByRole("dialog"));
    expect(picker.queryByText(/^(Modeled scenarios|Ratings)$/)).toBeNull();
    const search = picker.getByRole("searchbox");
    for (const value of removed) {
      fireEvent.change(search, {target: {value}});
      expect(picker.getByText("No filters found. Try another name.")).toBeVisible();
    }
    for (const value of kept) {
      fireEvent.change(search, {target: {value}});
      expect(picker.getByText(value)).toBeVisible();
    }
    await user.click(picker.getByRole("button", {name: "Close"}));
  }
}

it.each(markets)("keeps regular %s prices and excludes retired filters and columns", async asset => {
  const {user} = await openScreener(asset);
  const etf = asset === "etf";
  expect(screen.queryByRole("button", {name: "Extended hours"})).toBeNull();
  const row = within(screen.getByRole("row", {name: etf ? /^SPY / : /^JPM /}));
  for (const name of ["110.00 USD", "+1.25%"]) {
    expect(row.getByRole("cell", {name})).toBeVisible();
  }
  const removed = etf ? ["USD currency hedge", "Strategy (Vane)", "U.S. listing venue", "E048", "E058", "E083"]
    : ["IPO date", "IPO offer price", "Model Total debt", "Holder count date", "FY debt per current employee"];
  const kept = etf ? [] : ["Revenue estimate", "Earnings per share estimate", "FY revenue per current employee"];
  await checkPickers(user, [...removed, "Pre-market", "Post-market", "Pre Δ", "Post Δ", "Extended hours",
    "Symbol currency", "Registration country", "CFI classification", "Awesome oscillator", "Last regular print"],
    [...kept, "Exchange", "VWAP · 5 min bars", "Pivot points Classic", "Average daily range %"]);
}, 15000);

it.each(markets)("limits %s Beta comparisons to other periods and clears self-comparisons", async asset => {
  const {user} = await openScreener(asset);
  const modal = await pick(user, "beta", "Beta");
  const period = modal.getByRole("combobox", {name: "Period or line"});
  const compare = modal.getByRole("combobox", {name: "Compare with"});
  const options = () => screen.getAllByRole("option").map(option => option.textContent);
  expect(period).toHaveTextContent("252D");
  await user.click(compare);
  expect(options()).toEqual(["Value", "Beta 63D", "Beta 126D"]);
  await user.keyboard("{ArrowDown}{Enter}");
  expect(compare).toHaveTextContent("Beta 63D");
  expect(button("Apply")).toBeEnabled();
  await user.click(period);
  await user.click(screen.getByRole("option", {name: "63D"}));
  expect(compare).toHaveTextContent("Value");
  expect(modal.getByLabelText("Value")).toHaveValue(null);
  expect(button("Apply")).toBeDisabled();
  await user.click(compare);
  expect(options()).toEqual(["Value", "Beta 252D", "Beta 126D"]);
});

it("clears the MACD signal comparison when switching to the histogram", async () => {
  const {user} = await openScreener();
  const modal = await pick(user, "macd", /Moving average convergence divergence/);
  const period = modal.getByRole("combobox", {name: "Period or line"});
  await user.click(modal.getByRole("combobox", {name: "Compare with"}));
  await user.click(screen.getByRole("option", {name: "MACD Signal"}));
  expect(button("Apply")).toBeEnabled();
  await user.click(period);
  await user.click(screen.getByRole("option", {name: "Histogram"}));
  expect(modal.queryByRole("combobox", {name: "Compare with"})).toBeNull();
  expect(button("Apply")).toBeDisabled();
  await user.type(modal.getByLabelText("Value"), "0");
  expect(button("Apply")).toBeEnabled();
  await user.click(period);
  await user.click(screen.getByRole("option", {name: "Line"}));
  expect(modal.getByRole("combobox", {name: "Compare with"})).toHaveTextContent("Value");
});

it("previews a range, edits it, combines a price comparison, and removes both without fetching", async () => {
  const {user, request} = await openScreener();
  const modal = await pick(user, "rsi", /Relative strength index/);
  await user.click(modal.getByRole("combobox", {name: "Condition"}));
  await user.click(screen.getByRole("option", {name: "Between"}));
  await user.type(modal.getByLabelText("Minimum"), "45");
  await user.type(modal.getByLabelText("Maximum"), "30");
  expect(button("Apply")).toBeDisabled();
  await user.clear(modal.getByLabelText("Maximum"));
  await user.type(modal.getByLabelText("Maximum"), "60");
  expect(modal.getByRole("status")).toHaveTextContent("1 of 2 match");
  await user.click(button("Apply"));
  expect(screen.getByText("JPM")).toBeVisible();
  expect(screen.queryByText("AAPL")).toBeNull();
  await user.click(button("RSI 14 45–60"));
  await user.clear(screen.getByLabelText("Maximum"));
  await user.type(screen.getByLabelText("Maximum"), "70");
  await user.click(button("Save changes"));
  expect(screen.getByText("AAPL")).toBeVisible();
  const price = await pick(user, "price", "Price");
  await user.click(price.getByRole("combobox", {name: "Condition"}));
  await user.click(screen.getByRole("option", {name: "Above"}));
  await user.click(price.getByRole("combobox", {name: "Compare with"}));
  expect(screen.queryByRole("option", {name: /Camarilla|DeMark|Fibonacci|Woodie/})).toBeNull();
  expect(screen.queryAllByRole("option", {name: /Trailing EPS|Reported quarterly EPS/})).toHaveLength(0);
  expect(screen.getByRole("option", {name: "Classic Pivot"})).toBeVisible();
  await user.click(screen.getByRole("option", {name: "SMA 200D"}));
  await user.click(button("Apply"));
  expect(screen.getByText("AAPL")).toBeVisible();
  expect(screen.queryByText("JPM")).toBeNull();
  await user.click(button("SMA 200D"));
  await user.click(button("Remove Price > SMA 200D"));
  expect(screen.getByText("JPM")).toBeVisible();
  await user.click(button("Reset"));
  expect(screen.queryByText("RSI 14")).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
});

it("enriches all detail batches and leaves legacy saved screens untouched", async () => {
  localStorage.setItem("vane.screener.presets.stock.v1", "[null,{}]");
  const {user, request} = await openScreener();
  request.mockResolvedValueOnce(Response.json({...snapshot, details: true}));
  for (const [i, symbol] of ["JPM", "AAPL"].entries()) {
    request.mockResolvedValueOnce(Response.json({asset: "stock", as_of: snapshot.as_of, next: i === 0 ? 1 : null,
      items: {[symbol]: {metrics: {S162: (i + 1) * 1000}, missing: [], retrieved: snapshot.as_of}}}));
  }
  await user.click(button("Refresh"));
  await user.click(button("Valuation"));
  expect(await screen.findByText("$2,000.00")).toBeVisible();
  expect(screen.getByText("$1,000.00")).toBeVisible();
  const marketCap = await pick(user, "S162", /Market capitalization/);
  await user.type(marketCap.getByLabelText(/Value/), "1500");
  await user.click(button("Apply"));
  expect(screen.getByText("AAPL")).toBeVisible();
  expect(screen.queryByText("JPM")).toBeNull();
  expect(request.mock.calls.slice(2).map(([u]) => new URL(u, "http://localhost").searchParams.get("offset"))).toEqual(["0", "1"]);
  expect(button("Market cap ≥ $1,500")).toBeVisible();
  expect(localStorage.getItem("vane.screener.presets.stock.v1")).toBe("[null,{}]");
}, 15000);

it("isolates maturity rules, buyback dates and corporate holdings between bond lists", async () => {
  const {user, request} = await openScreener();
  const bonds = {...snapshot, asset: "bond", dates: [], rows: ["2030-06-15", "2051-06-15"].map((date, i) =>
    ({name: `U.S. Treasury Bond · ${date}`, symbol: "912810AB" + i, sector: "Bond", price: null, history: [],
      metrics: {B015: date, B009: "Bond", B905: "2026-12-21", B028: 4.25}}))};
  request.mockResolvedValueOnce(Response.json(bonds));
  await user.click(button("Stock Screener"));
  await user.click(button("Bonds"));
  expect(await screen.findByText("912810AB0")).toBeVisible();
  expect(screen.getAllByText("U.S. Treasury Bond")).toHaveLength(2);
  expect(screen.getByText("2030-06-15")).toBeVisible();
  expect(screen.queryByRole("button", {name: "Save 912810AB0"})).toBeNull();
  const maturity = await pick(user, "B015", "Maturity");
  fireEvent.change(maturity.getByLabelText("Value"), {target: {value: "2050-01-01"}});
  expect(maturity.getByRole("status")).toHaveTextContent("1 of 2 match");
  await user.click(button("Apply"));
  expect(screen.queryByText("912810AB0")).toBeNull();
  await user.click(button("Buybacks"));
  expect(screen.getByText("2026-12-21")).toBeVisible();
  expect(screen.getByText("4.250%")).toBeVisible();
  request.mockResolvedValueOnce(Response.json({...bonds, scope: "LQD", universe_size: 1, rows: [
    {...bonds.rows[0], symbol: "LABCDE123", name: "Example issuer", metrics: {B015: "2031-06-15", B922: 5.2}}]}));
  await user.click(button("Bond market"));
  await user.click(button(/^LQD holdings/));
  expect(await screen.findByText("Example issuer")).toBeVisible();
  expect(screen.getByText("5.200%")).toBeVisible();
  expect(screen.queryByRole("button", {name: /^(Ratings|Guarantees)$/})).toBeNull();
  expect(button("Call terms")).toBeVisible();
  await checkPickers(user, ["Parent median", "Fitch parent", "Guaranteed at issue", "Guarantee type", "Parent guarantor"],
    ["Make-whole cutoff", "Fund YTM"]);
  expect(screen.queryByText("Buybacks")).toBeNull();
  expect(screen.queryByText("Reset")).toBeNull();
  expect(request.mock.calls.at(-1)?.[0]).toBe("/api/screener?asset=bond&fund=LQD");
}, 15000);

it("isolates ETF snapshots, filters, columns and refreshes", async () => {
  const {user, request} = await openScreener();
  const etfs = {...snapshot, asset: "etf", partial: true, warnings: ["Partial coverage."],
    rows: [{...snapshot.rows[0], symbol: "SPY", name: "SPDR", sector: "US equity", history: [], metrics: {S096: 58}}]};
  request.mockResolvedValue(Response.json(etfs));
  await user.type(screen.getByRole("searchbox",{name:"Search symbols"}), "JPM");
  await user.click(button("Stock Screener"));
  await user.click(button("ETFs"));
  expect(await screen.findByText("SPY")).toBeVisible();
  expect(screen.getByText("Partial coverage.")).toBeVisible();
  expect(screen.getByRole("heading", {name: "All ETFs"})).toBeVisible();
  await user.click(button("Technicals"));
  expect(button("Tech rating")).toBeVisible();
  const modal = await pick(user, "rsi", /Relative strength index/);
  await user.type(modal.getByLabelText("Value"), "50");
  await user.click(button("Apply"));
  await user.click(button("ETF Screener"));
  await user.click(button("Stocks"));
  expect(screen.getByRole("searchbox",{name:"Search symbols"})).toHaveValue("JPM");
  expect(screen.queryByText("RSI 14 ≥ 50")).toBeNull();
  await user.click(button("Stock Screener"));
  await user.click(button("ETFs"));
  expect(button("RSI 14 ≥ 50")).toBeVisible();
  expect(screen.getByRole("link", {name: "SPY SPDR"})).toBeVisible();
  request.mockResolvedValueOnce(Response.json(etfs));
  await user.click(button("Refresh"));
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    "/api/screener", "/api/screener?asset=etf", "/api/screener?asset=etf&refresh=true",
  ]);
});

it("adds a column without removing missing rows and sorts them last in either direction", async () => {
  const {user} = await openScreener();
  const modal = await pick(user, "rel vol", "Relative volume Rel vol");
  await user.click(modal.getByRole("combobox", {name: "Condition"}));
  await user.click(screen.getByRole("option", {name: "Show column"}));
  expect(modal.getByRole("status")).toHaveTextContent("1 of 2 available");
  await user.click(button("Apply"));
  const table = within(screen.getByRole("table"));
  const sort = table.getByRole("button", {name: "Rel vol 10D"});
  for (const direction of ["descending", "ascending"]) {
    await user.click(sort);
    expect(sort.parentElement).toHaveAttribute("aria-sort", direction);
    expect(table.getAllByRole("row")[2]).toHaveTextContent("JPM");
  }
});

it("navigates nested filter menus, supports undo and redo, and inserts a column directly", async () => {
  const {user, request} = await openScreener();
  expect(screen.queryByRole("button", {name: /Screener settings|More options|Screen menu/})).toBeNull();
  expect(screen.getByRole("heading", {name: "All stocks"})).toBeVisible();
  expect(screen.queryByText("US · 2 stocks")).toBeNull();
  expect(button("Symbol 2")).toBeVisible();
  await user.click(button("Add filter"));
  const menu = within(screen.getByRole("dialog"));
  expect(menu.queryByText("Imported data")).toBeNull();
  await user.click(menu.getByRole("button", {name:/Technicals/}));
  await user.click(menu.getByRole("button", {name:/Relative strength index/}));
  await user.type(menu.getByLabelText("Value"), "55");
  await user.click(button("Apply"));
  expect(screen.queryByText("JPM")).toBeNull();
  await user.click(button("Undo last action"));
  expect(screen.getByText("JPM")).toBeVisible();
  await user.click(button("Redo last action"));
  expect(screen.queryByText("JPM")).toBeNull();
  await user.click(button("Add column"));
  await user.type(screen.getByRole("searchbox", {name:"Search filters"}), "S097");
  await user.click(button(/Simple moving average/));
  await user.click(within(screen.getByRole("dialog")).getByRole("button",{name:"Add column"}));
  expect(screen.getByText("AAPL")).toBeVisible();
  expect(request).toHaveBeenCalledTimes(1);
},15000);
it("keeps keyboard selection inside the themed list and closes it before the filter editor", async () => {
  const {user} = await openScreener();
  await user.click(button("Full screen"));
  const modal = await pick(user, "S097", /Simple moving average/);
  const period = modal.getByRole("combobox", {name: "Period or line"});
  await user.click(period);
  await user.keyboard("{End}{Enter}");
  expect(period).toHaveTextContent("200D");
  const condition = modal.getByRole("combobox", {name: "Condition"});
  await user.click(condition);
  expect(screen.getByRole("option", {name: "At least", selected: true})).toBeVisible();
  await user.keyboard("{ArrowDown}{Escape}");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(condition).toHaveFocus();
  expect(condition).toHaveTextContent("At least");
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(button("Add filter")).toHaveFocus();
  expect(button("Exit full screen")).toBeVisible();
});
