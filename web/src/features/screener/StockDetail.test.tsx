import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Durability, Stock } from "./screener";
import StockDetail from "./StockDetail";

const stock: Stock = {
  symbol: "SAMP", name: "Sample Company", sector: "Industrials", industry: "Consumer Services",
  sp500: true, nasdaq100: false, as_of: "2026-12-11", earnings: "2027-01-15", options: true,
  price: 79, market_cap: 23e9, pe: 13.2, peer_group: "Consumer Services", peer_pe: 16.1, pe_count: 4, pe_rank: 25,
  high_52w: 100, avg_200d: 89.25, drawdown: -21, roe: 23, growth: 8, margin: 11, debt_equity: 1.25,
  fcf_yield: 6.5, profitable_years: 4, quality: 83, valuation: 73, vs_200d: -11.48,
  roic: 16, net_leverage: 1.2, ev_ebitda: 9, peer_ev_ebitda: 15, historical_ev_ebitda: 10,
  ev_group: "Consumer Services", normal_yield: 6, fair_price: 47.4, safety_margin: -66.67,
  warnings: ["Operating margin down 2.1 pp year over year"],
  quality_parts: [
    {label: "3Y average ROIC", value: 16, unit: "pct", points: 20, weight: 25},
    {label: "Positive FCF years", value: 4, unit: "years", points: 20, weight: 20},
    {label: "Net debt / EBITDA", value: 1.2, unit: "x", points: 12, weight: 20},
    {label: "3Y earnings CAGR", value: 10, unit: "pct", points: 15, weight: 15},
    {label: "Operating margin range", value: 4.5, unit: "pp", points: 7.5, weight: 10},
    {label: "Annual share change", value: -0.4, unit: "pct", points: 8.5, weight: 10},
  ],
  value_parts: [
    {label: "Normalized FCF yield", value: 6, unit: "pct", points: 24, weight: 40},
    {label: "EV/EBITDA discount vs peers", value: 40, unit: "pct", points: 30, weight: 30},
    {label: "Discount vs own history", value: 10, unit: "pct", points: 18.8, weight: 30},
  ],
  annual: [2022, 2023, 2024, 2025].map((year, index) => ({
    year, end: year + "-12-31", revenue: (23 + index) * 1e9, net_income: (2 + index / 4) * 1e9, fcf: 1.5e9,
  })),
};
const history = {
  high_close: { date: "2019-12-19", value: 125 },
  prices: [
    { date: "2022-12-30", value: 45 }, { date: "2023-12-29", value: 62 },
    { date: "2024-12-31", value: 72 }, { date: "2025-12-11", value: 88 },
    { date: "2025-12-31", value: 93 }, { date: "2026-12-10", value: 81 },
    { date: stock.as_of, value: stock.price },
  ],
  valuations: stock.annual.map(({ end }, i) => ({ date: end, value: 10 + i * 4 })),
};
const overlay = { name: "P/E on price chart" };
const durability: Durability = {
  years: 11, compounder: true, on_sale: false, risks: stock.warnings, recent: true, quarter_end: "2026-09-30",
  revenue_years: 9, positive_years: 10, fcf_cagr: 11.9, median_roic: 19,
  pe_rank: 20, yield_rank: 80, median_pe: 18, median_yield: 3.8, observations: 10,
  checks: [
    {label: "Revenue grew in 8 of 10 years", value: "9/10", passed: true},
    {label: "Median ROIC above 15%", value: "19%", passed: true},
  ],
  sale_checks: [
    {label: "At least 15% below 52W high", value: "−21%", passed: true},
    {label: "No recent warnings", value: "1 flag", passed: false},
  ],
  annual: Array.from({length: 11}, (_, i) => ({
    ...stock.annual[0], year: 2015 + i, end: (2015 + i) + "-12-31", fcf_per_share: 1.37 + i,
  })),
};

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("opens the selected stock and switches between price and valuation without refetching", async () => {
  const request = vi.fn().mockResolvedValue({ ok: true, json: async () => history });
  vi.stubGlobal("fetch", request);
  const onOptions = vi.fn();
  const onClose = vi.fn();
  render(<StockDetail stock={stock} onOptions={onOptions} onClose={onClose}/>);
  const detail = within(screen.getByRole("dialog", { name: /SAMP/ }));
  const chart = await detail.findByRole("region", { name: "SAMP price history" });
  expect(chart).toHaveTextContent("$79.00");
  expect(request).toHaveBeenCalledWith("/api/screener/SAMP/history", expect.anything());
  expect(detail.getByRole("button", { name: "Price" })).toHaveAttribute("aria-pressed", "true");
  expect(detail.queryByRole("group", overlay)).toBeNull();
  fireEvent.click(detail.getByRole("button", { name: "Price + P/E" }));
  expect(within(chart).getByRole("group", overlay)).toHaveTextContent("13.2×");
  fireEvent.click(detail.getByRole("button", { name: "Price" }));
  expect(detail.queryByRole("group", overlay)).toBeNull();
  fireEvent.click(detail.getByRole("button", { name: "Price + P/E" }));
  expect(detail.getByRole("group", overlay)).toHaveTextContent("13.2×");
  fireEvent.click(detail.getByRole("button", { name: "P/E" }));
  const valuations = detail.getByRole("region", { name: "Historical P/E" });
  expect(valuations).toHaveTextContent("Current TTM13.2×");
  expect(valuations).toHaveTextContent("1 of 4 fiscal year-end readings");
  expect(detail.getByRole("table", { name: "Annual financials" })).toHaveTextContent("$26B");
  expect(valuations).toHaveTextContent("Peer median 16.1×");
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(detail.getByRole("button", { name: "Open in Options" }));
  expect(onOptions).toHaveBeenCalledWith("SAMP");
  fireEvent.click(detail.getByRole("button", { name: "Close stock details" }));
  expect(onClose).toHaveBeenCalledOnce();
});

it("separates quality, value and drawdown and displays the model assumptions", async () => {
  const request = vi.fn().mockResolvedValue({ ok: true, json: async () => history });
  vi.stubGlobal("fetch", request);
  render(<StockDetail stock={stock} onOptions={vi.fn()} onClose={vi.fn()}/>);
  expect(await screen.findByText("-36.8%")).toBeVisible();
  const prices = screen.getByLabelText("Price context");
  expect(prices).toHaveTextContent("$125.00 · Dec 19, 2019");
  expect(prices).toHaveTextContent("-11.5%");
  expect(prices).toHaveTextContent("-21.0%");
  expect(screen.getByRole("list", {name: "Fundamental risks"})).toHaveTextContent(stock.warnings[0]);
  const quality = screen.getByRole("table", {name: "Quality factors"});
  expect(quality).toHaveTextContent("16.0%20 / 25");
  expect(quality).toHaveTextContent("4 of 4");
  expect(quality).toHaveTextContent("4.5 pp");
  expect(quality).toHaveTextContent("1.2×");
  const model = screen.getByRole("region", {name: "Cash flow valuation"});
  expect(model).toHaveTextContent("$47.40");
  expect(model).toHaveTextContent("-66.7%");
  expect(model).toHaveTextContent("zero growth, no net borrowing and a 10% required return");
  fireEvent.click(screen.getByRole("button", {name: /Value.*73/}));
  expect(screen.getByRole("table", {name: "Value factors"})).toHaveTextContent("40.0%30 / 30");
  expect(screen.getByLabelText("EV/EBITDA comparison")).toHaveTextContent("Peer median15.0×");
  expect(request).toHaveBeenCalledOnce();
});

it("shows incomplete scores without substituting zero for missing inputs", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => history }));
  const partial = {...stock, quality: null, warnings: [],
    quality_parts: [{...stock.quality_parts[0], value: null, points: null}]};
  render(<StockDetail stock={partial} onOptions={vi.fn()} onClose={vi.fn()}/>);
  expect(await screen.findByRole("button", {name: /Quality.*Unrated/})).toBeVisible();
  expect(screen.getByRole("table", {name: "Quality factors"})).toHaveTextContent("3Y average ROIC—— / 25");
  expect(screen.queryByRole("list", {name: "Fundamental risks"})).toBeNull();
});

it("shows only fiscal readings within the price range plus the current trailing P/E", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => history }));
  render(<StockDetail stock={stock} onOptions={vi.fn()} onClose={vi.fn()}/>);
  const chart = within(await screen.findByRole("region", { name: "SAMP price history" }));
  fireEvent.click(screen.getByRole("button", { name: "Price + P/E" }));
  const marks = () => within(chart.getByRole("group", overlay));
  expect(marks().getAllByRole("button")).toHaveLength(5);
  fireEvent.click(marks().getByRole("button", { name: /14\.0×.*Dec 31, 2023.*Dec 29, 2023/ }));
  expect(chart.getByText("$62.00")).toBeVisible();
  expect(chart.getByText("Dec 29, 2023")).toBeVisible();
  expect(marks().getByText("Latest P/E")).toBeVisible();
  fireEvent.click(chart.getByRole("button", { name: "1Y" }));
  expect(marks().getAllByRole("button")).toHaveLength(2);
  expect(marks().getByRole("button", { name: /22\.0×.*Dec 31, 2025/ })).toBeVisible();
  expect(marks().getByRole("button", { name: /TTM.*13\.2×.*Dec 11, 2026/ })).toBeVisible();
  fireEvent.click(chart.getByRole("button", { name: "All" }));
  expect(marks().getAllByRole("button")).toHaveLength(5);
});

it("skips unmatched fiscal readings and never puts current P/E on a stale quote", async () => {
  const data = {
    prices: history.prices.filter(point => !["2024-12-31", stock.as_of].includes(point.date)),
    valuations: [...history.valuations, { date: "2026-12-12", value: 29 }],
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => data }));
  render(<StockDetail stock={stock} onOptions={vi.fn()} onClose={vi.fn()}/>);
  fireEvent.click(screen.getByRole("button", { name: "Price + P/E" }));
  const marks = await screen.findByRole("group", overlay);
  expect(screen.getByLabelText("Price context")).not.toHaveTextContent("$125.00");
  expect(marks).toHaveTextContent("22.0×");
  expect(marks).not.toHaveTextContent(/18\.0×|29\.0×|13\.2×/);
});

it("still shows the price chart without any P/E observations", async () => {
  const data = { ...history, valuations: [] };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => data }));
  render(<StockDetail stock={{...stock, pe: null, pe_count: 0, pe_rank: null}} onOptions={vi.fn()} onClose={vi.fn()}/>);
  expect(await screen.findByRole("region", { name: "SAMP price history" })).toHaveTextContent("$79.00");
  expect(screen.getByRole("button", { name: "Price + P/E" })).toBeDisabled();
  expect(screen.queryByRole("group", overlay)).toBeNull();
});

it("keeps the price chart when the selected range contains no P/E readings", async () => {
  const data = { ...history, valuations: history.valuations.slice(0, 3) };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => data }));
  render(<StockDetail stock={{...stock, pe: null, pe_count: 3, pe_rank: null}} onOptions={vi.fn()} onClose={vi.fn()}/>);
  const chart = within(await screen.findByRole("region", { name: "SAMP price history" }));
  fireEvent.click(screen.getByRole("button", { name: "Price + P/E" }));
  fireEvent.click(chart.getByRole("button", { name: "1Y" }));
  expect(chart.getByText("No P/E in this range")).toBeVisible();
  expect(chart.getByText("$79.00")).toBeVisible();
  fireEvent.click(chart.getByRole("button", { name: "All" }));
  expect(chart.getByRole("group", overlay)).toHaveTextContent("18.0×");
});

it("keeps the snapshot usable during a history failure and handles unrated companies", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockRejectedValueOnce(new Error("Unavailable"))
    .mockResolvedValueOnce({ ok: true, json: async () => history }));
  const unrated = {...stock, sector: "Financials", quality: null, valuation: null, quality_parts: [], value_parts: []};
  render(<StockDetail stock={unrated} onOptions={vi.fn()} onClose={vi.fn()}/>);
  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(screen.getByText("$79.00")).toBeVisible();
  expect(screen.getByText("Unrated")).toBeVisible();
  expect(screen.queryByRole("group", { name: "Score breakdown" })).toBeNull();
  fireEvent.click(retry);
  expect(await screen.findByRole("region", { name: "SAMP price history" })).toBeVisible();
});

it("separates a compounder's record from sale criteria and reveals deeper payment network metrics", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => history }));
  const network = {...stock, sector: "Financials", industry: "Transaction & Payment Processing Services", durability};
  render(<StockDetail stock={network} onOptions={vi.fn()} onClose={vi.fn()}/>);
  await screen.findByRole("region", {name: "SAMP price history"});
  const record = screen.getByRole("region", {name: "Compounder"});
  expect(record).toHaveTextContent("Qualifies");
  expect(record).toHaveTextContent("Revenue grew in 8 of 10 years9/10");
  const sale = screen.getByRole("region", {name: "On Sale"});
  expect(sale).toHaveTextContent("Outside criteria");
  expect(sale).toHaveTextContent("No recent warnings1 flag");
  expect(screen.getByRole("list", {name: "Fundamental risks"})).toHaveTextContent(stock.warnings[0]);
  const table = within(sale).getByRole("table", {name: "Valuation vs own history"});
  expect(table).toHaveTextContent("P/E13.2×18.0×20%");
  expect(table).toHaveTextContent("FCF yield6.5%3.8%80%");
  fireEvent.click(screen.getByText("Deep Value"));
  expect(screen.getByRole("table", {name: "Quality factors"})).toHaveTextContent("16.0%");
});

it("shows incomplete checks and missing history separately from zero and enables ten years of FCF per share", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => history }));
  const partial = {...durability, recent: false, quarter_end: null, risks: [], pe_rank: 0, yield_rank: null,
    sale_checks: [{label: "Recent quarter", passed: null, value: "—"}]};
  render(<StockDetail stock={{...stock, warnings: [], durability: partial}} onOptions={vi.fn()} onClose={vi.fn()}/>);
  await screen.findByRole("region", {name: "SAMP price history"});
  const sale = screen.getByRole("region", {name: "On Sale"});
  expect(sale).toHaveTextContent("Incomplete data");
  expect(sale).toHaveTextContent("P/E13.2×18.0×0%");
  expect(sale).toHaveTextContent("FCF yield6.5%3.8%—");
  const annual = within(screen.getByRole("table", {name: "Annual financials"}));
  expect(annual.getAllByRole("row")).toHaveLength(5);
  expect(annual.getAllByRole("row")[1]).toHaveTextContent("$11.37");
  fireEvent.click(screen.getByRole("button", {name: "Show 10 years"}));
  expect(annual.getAllByRole("row")).toHaveLength(11);
  expect(annual.getAllByRole("row").at(-1)).toHaveTextContent("2016-12");
  fireEvent.click(screen.getByRole("button", {name: "Latest 4 years"}));
  expect(annual.getAllByRole("row")).toHaveLength(5);
});

it("changes watchlist membership without closing or reloading the stock chart", async () => {
  const request = vi.fn().mockResolvedValue({ ok: true, json: async () => history });
  vi.stubGlobal("fetch", request);
  const props = {stock, onOptions: vi.fn(), onClose: vi.fn(), onToggleWatch: vi.fn()};
  const {rerender} = render(<StockDetail {...props}/>);
  await screen.findByRole("region", {name: "SAMP price history"});
  fireEvent.click(screen.getByRole("button", {name: "Add SAMP to watchlist", pressed: false}));
  rerender(<StockDetail {...props} watched/>);
  fireEvent.click(screen.getByRole("button", {name: "Remove SAMP from watchlist", pressed: true}));
  expect(props.onToggleWatch).toHaveBeenCalledTimes(2);
  expect(props.onClose).not.toHaveBeenCalled();
  expect(request).toHaveBeenCalledOnce();
});
