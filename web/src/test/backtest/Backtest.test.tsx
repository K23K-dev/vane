import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "../../App";
import { equalWeights, example } from "../../features/backtest/useBacktest";
import { yearsBefore } from "../../lib/returns";
import { storageKeys } from "../../lib/storage";
import { TabCacheProvider } from "../../lib/tabCache";
import Backtest from "../../features/backtest/Backtest";

beforeEach(() => {
  vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
});

function install() {
  const request = vi.fn(async (url: string) => {
    if (url === "/api/backtest/rates/treasury") return {ok:true, json:async () => ({rates:[{date:"2025-12-31",value:4}]})};
    const symbol = url.split("/").at(-1);
    if (symbol === "BAD") return {ok:false, json:async () => ({detail:"No history for BAD."})};
    const prices = [
      {date:"2025-12-31", value:100}, {date:"2026-01-02", value:100},
      {date:"2026-12-11", value:symbol === "BND" ? 90 : 110},
    ];
    return {ok:true, json:async () => ({symbol,prices})};
  });
  vi.stubGlobal("fetch",request);
  return request;
}

const click = (name: string) => fireEvent.click(screen.getByRole("button", {name}));
const edit = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), {target:{value}});
const table = () => screen.getByRole("table", {name:"Portfolio comparison"});

function planButton(index: number) {
  const portfolio = within(screen.getByRole("region", {name:"Portfolio " + index}));
  return portfolio.getByRole("button", {name:/^Entry plan/});
}

function chooseEntry(index: number, strategy: string) {
  const portfolio = within(screen.getByRole("region",{name:"Portfolio " + index}));
  if (planButton(index).getAttribute("aria-expanded") === "false") fireEvent.click(planButton(index));
  fireEvent.click(portfolio.getByRole("combobox", {name:"Entry strategy"}));
  fireEvent.click(screen.getByRole("option", {name:strategy}));
}

it("keeps entry settings with their portfolio and flags invalid plans while collapsed", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("slider");
  expect(screen.queryByLabelText("Cash reserve")).toBeNull();
  expect(planButton(1)).toHaveTextContent("Lump sum · 0% cash");
  chooseEntry(2, "DCA");
  edit("Months", "1");
  fireEvent.click(planButton(2));
  expect(planButton(2)).toHaveTextContent("Check plan");
  fireEvent.click(planButton(2));
  edit("Months", "6");
  edit("Cash reserve", "20");
  click("Remove Portfolio 1");
  expect(planButton(1)).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByLabelText("Cash reserve")).toHaveValue(20);
  fireEvent.click(planButton(1));
  expect(planButton(1)).toHaveTextContent("DCA · 6 mo · 20% cash");
  fireEvent.click(planButton(1));
  click("Reset");
  expect(planButton(1)).toHaveAttribute("aria-expanded", "false");
  expect(planButton(1)).toHaveTextContent("Lump sum · 0% cash");
  expect(request).toHaveBeenCalledTimes(4);
});

it("resizes the suggested tiers on mode and budget changes but preserves custom purchases", async () => {
  install();
  render(<Backtest/>);
  await screen.findByRole("slider");
  const first = within(screen.getByRole("region",{name:"Portfolio 1"}));
  chooseEntry(1,"Buy the dip");
  fireEvent.change(first.getByLabelText("Cash reserve"),{target:{value:"30"}});
  expect(first.getByLabelText("Portfolio 1 purchase 3")).toHaveValue(3500);
  chooseEntry(1,"Hybrid");
  expect(first.getByLabelText("Portfolio 1 purchase 3")).toHaveValue(700);
  edit("Initial investment","20000");
  expect(first.getByLabelText("Portfolio 1 purchase 1")).toHaveValue(560);
  edit("Portfolio 1 purchase 1","100");
  edit("Initial investment","30000");
  expect(first.getByLabelText("Portfolio 1 purchase 1")).toHaveValue(100);
  chooseEntry(1,"Buy the dip");
  expect(first.getByText(/left to allocate/)).toBeVisible();
  click("Balance last tier");
  expect(first.queryByText(/left to allocate/)).toBeNull();
  expect(first.getByLabelText("Portfolio 1 purchase 3")).toHaveValue(20060);
  click("Add tier");
  expect(first.getByLabelText("Portfolio 1 drop 4")).toHaveValue(30);
  click("Remove tier 4 from Portfolio 1");
  expect(first.queryByLabelText("Portfolio 1 drop 4")).toBeNull();
});

it("runs copies of a portfolio independently, reuses rates and restores their entry plans", async () => {
  const request = install();
  window.history.replaceState({},"","/?view=backtest");
  const initial = render(<App/>);
  await screen.findByRole("slider");
  click("Remove Portfolio 2");
  click("Duplicate Portfolio 1");
  chooseEntry(2,"DCA");
  edit("Months","6");
  click("Duplicate Portfolio 2");
  chooseEntry(3,"Hybrid");
  edit("Portfolio 3 purchase 1","300");
  expect(screen.getByLabelText("Portfolio 3 name")).toHaveValue("Berkshire 3");
  click("Run backtest");
  const activity = await screen.findByRole("region",{name:"Entry activity"});
  expect(activity).toHaveTextContent("Hybrid");
  expect(activity).toHaveTextContent("DCA");
  expect(activity).toHaveTextContent("Lump sum");
  expect(activity).toHaveTextContent("Unfilled");
  expect(request.mock.calls.filter(([url]) => url.endsWith("treasury"))).toHaveLength(1);
  click("Cash");
  expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", expect.stringContaining("Berkshire 2"));
  expect(screen.getByText(/Cash earned no interest/)).toBeVisible();
  initial.unmount();
  render(<App/>);
  await screen.findByRole("region",{name:"Entry activity"});
  expect(planButton(2)).toHaveTextContent("DCA · 6 mo");
  fireEvent.click(planButton(2));
  fireEvent.click(planButton(3));
  expect(screen.getByLabelText("Portfolio 3 purchase 1")).toHaveValue(300);
  expect(screen.getAllByLabelText("Months")[0]).toHaveValue(6);
  edit("Portfolio 3 drop 1","70");
  click("Run backtest");
  expect(await screen.findByRole("alert")).toHaveTextContent(/increasing drops/);
  expect(screen.getByRole("region",{name:"Entry activity"})).toBeVisible();
});

it("opens by URL, normalizes BRK.B and shares one price request per symbol across reruns", async () => {
  const request = install();
  window.history.replaceState({}, "", "/?view=backtest");
  render(<App/>);
  expect(await screen.findByRole("table", {name:"Portfolio comparison"})).toHaveTextContent("$10,200.00");
  expect(screen.getByRole("link", {name:"Backtest",current:"page"})).toBeVisible();
  // The table can render before the Sharpe effect requests Treasury rates.
  await waitFor(() => expect(request.mock.calls.map(([url]) => url).sort()).toEqual(
    ["BND","BRK-B","VTI","rates/treasury"].map(s => "/api/backtest/" + s)));
  edit("Monthly deposit", "100");
  const rebalance = screen.getByRole("combobox", {name: "Rebalance"});
  fireEvent.click(rebalance);
  expect(screen.getByRole("option", {name: "Annually", selected: true})).toBeVisible();
  fireEvent.click(screen.getByRole("option", {name: "Quarterly"}));
  expect(rebalance).toHaveTextContent("Quarterly");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(screen.getByText(/previous run/)).toBeVisible();
  click("Run backtest");
  expect(await within(table()).findByRole("row", {name: /Berkshire.*\$11,210.00/})).toBeVisible();
  expect(request).toHaveBeenCalledTimes(4);
});

it("resolves MercadoLibre on Run without requiring a suggestion click", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("table", {name: "Portfolio comparison"});
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  request.mockClear();
  edit("Portfolio 1 ticker 1", "MercadoLibre");
  expect(request).not.toHaveBeenCalled();
  click("Run backtest");
  await waitFor(() => expect(request.mock.calls.map(([url]) => url)).toEqual(["/api/backtest/MELI"]));
  expect(screen.getByLabelText("Portfolio 1 ticker 1")).toHaveValue("MELI");
  await waitFor(() => {
    const saved = JSON.parse(localStorage.getItem(storageKeys.localBacktest) ?? "null");
    expect(saved?.draft.portfolios[0].holdings[0].symbol).toBe("MELI");
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("asks for a specific share class before running an ambiguous company name", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("table", {name: "Portfolio comparison"});
  // The initial Sharpe lookup can start after the comparison table appears.
  await waitFor(() => expect(request.mock.calls.map(([url]) => url)).toContain("/api/backtest/rates/treasury"));
  request.mockClear();
  edit("Portfolio 1 ticker 1", "Google");
  click("Run backtest");
  expect(await screen.findByRole("alert")).toHaveTextContent(/Several tickers match GOOGLE/);
  expect(request).not.toHaveBeenCalled();
});

it("projects the completed backtest, ignoring unsaved edits and keeping per-ticker assumptions", async () => {
  const request = install();
  window.history.replaceState({}, "", "/?view=backtest");
  render(<App/>);
  await screen.findByRole("table", {name:"Portfolio comparison"});
  edit("Monthly deposit", "100");
  click("Run backtest");
  await within(table()).findByRole("row", {name: /Berkshire.*\$11,210.00/});
  edit("Monthly deposit", "999");
  fireEvent.click(screen.getByRole("link", {name:"Projection"}));
  const source = await screen.findByRole("combobox", {name:"Start from"});
  edit("Projected CAGR for VOO", "6");
  edit("Projected CAGR for JAAA", "2");
  fireEvent.click(source);
  fireEvent.click(screen.getByRole("option", {name:"Berkshire"}));
  expect(screen.getByLabelText("Starting balance")).toHaveValue(11210);
  expect(screen.getByLabelText("Monthly deposit")).toHaveValue(100);
  expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(6);
  expect(screen.getByLabelText("Projected CAGR for JAAA")).toHaveValue(2);
  expect(screen.getByRole("slider", {name: "Projected balances"})).toBeVisible();
  fireEvent.click(screen.getByRole("link", {name:"Backtest"}));
  expect(await screen.findByLabelText("Monthly deposit")).toHaveValue(999);
  fireEvent.click(screen.getByRole("link", {name:"Projection"}));
  expect(await screen.findByRole("combobox", {name:"Start from"})).toHaveTextContent("Berkshire");
  expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(6);
  expect(screen.getByLabelText("Projected CAGR for JAAA")).toHaveValue(2);
  expect(request.mock.calls.map(([url]) => url).sort()).toEqual([
    "/api/backtest/BND", "/api/backtest/BRK-B", "/api/backtest/JAAA", "/api/backtest/VOO",
    "/api/backtest/VTI", "/api/backtest/rates/treasury",
  ]);
});

it("restores a saved portfolio without fetching or displaying its old benchmark", async () => {
  const request = install();
  const draft = example();
  localStorage.setItem("vane.backtest.v1", JSON.stringify({
    draft: {...draft, benchmark: "BAD", portfolios: [draft.portfolios[0]]},
  }));
  render(<Backtest/>);
  await screen.findByRole("slider");
  await waitFor(() => expect(request.mock.calls.map(([url]) => url)).toEqual(
    ["/api/backtest/BRK-B", "/api/backtest/rates/treasury"]));
  expect(screen.queryByLabelText("Benchmark")).toBeNull();
  expect(within(table()).getAllByRole("row")).toHaveLength(2);
  expect(localStorage.getItem("vane.backtest.v1")).not.toContain("benchmark");
});

it("rechecks a latest run after the Eastern date changes without applying unsaved changes", async () => {
  const request = install();
  const {rerender} = render(<TabCacheProvider><Backtest/></TabCacheProvider>);
  await screen.findByRole("slider");
  edit("Monthly deposit", "777");
  rerender(<TabCacheProvider>{null}</TabCacheProvider>);
  request.mockClear();
  vi.setSystemTime(new Date("2026-12-13T03:00:00Z")); // Still Dec 12 in New York.
  rerender(<TabCacheProvider><Backtest/></TabCacheProvider>);
  expect(screen.getByLabelText("End date")).toHaveValue("12/12/2026");
  expect(request.mock.calls.some(([url]) => url.endsWith("BRK-B"))).toBe(false);
  rerender(<TabCacheProvider>{null}</TabCacheProvider>);
  vi.setSystemTime(new Date("2026-12-14T22:00:00Z"));
  rerender(<TabCacheProvider><Backtest/></TabCacheProvider>);
  await waitFor(() => expect(screen.getByRole("button", {name: "Run backtest"})).toBeEnabled());
  expect(request.mock.calls.filter(([url]) => url.endsWith("BRK-B"))).toHaveLength(1);
  expect(screen.getByLabelText("End date")).toHaveValue("12/14/2026");
  expect(screen.getByLabelText("Monthly deposit")).toHaveValue(777);
  expect(JSON.parse(localStorage.getItem(storageKeys.localBacktest)!)).toMatchObject({
    latest: true, draft: {end: "2026-12-14", monthly: "0"},
  });
});

it("keeps a manually selected end date fixed on return and reload", async () => {
  const request = install();
  const {rerender, unmount} = render(<TabCacheProvider><Backtest/></TabCacheProvider>);
  await screen.findByRole("slider");
  edit("End date", "2026-12-11");
  fireEvent.blur(screen.getByLabelText("End date"));
  click("Run backtest");
  await waitFor(() => expect(screen.getByRole("button", {name: "Run backtest"})).toBeEnabled());
  rerender(<TabCacheProvider>{null}</TabCacheProvider>);
  request.mockClear();
  vi.setSystemTime(new Date("2026-12-14T22:00:00Z"));
  rerender(<TabCacheProvider><Backtest/></TabCacheProvider>);
  expect(screen.getByLabelText("End date")).toHaveValue("12/11/2026");
  expect(screen.getByRole("button", {name: "Run backtest"})).toBeEnabled();
  expect(request.mock.calls.some(([url]) => url.endsWith("BRK-B"))).toBe(false);
  unmount();
  render(<Backtest/>);
  await screen.findByRole("slider");
  expect(screen.getByLabelText("End date")).toHaveValue("12/11/2026");
});

it("keeps typed dates and calendar selections in sync without submitting the setup", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("slider");
  const start = screen.getByLabelText("Start date");
  edit("Start date", "2024-02-28");
  fireEvent.blur(start);
  expect(start).toHaveValue("02/28/2024");
  click("Choose start date");
  const calendar = screen.getByRole("dialog", {name: "Start date"});
  fireEvent.click(within(calendar).getByRole("button", {name: "February 29, 2024"}));
  expect(start).toHaveValue("02/29/2024");
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.keyDown(start, {key:"ArrowDown"});
  fireEvent.keyDown(screen.getByRole("dialog"), {key:"Escape"});
  expect(screen.getByRole("button", {name:"Choose start date"})).toHaveFocus();
  edit("Start date", "02/29/2023");
  expect(start).toHaveAttribute("aria-invalid", "true");
  expect(request).toHaveBeenCalledTimes(4);
  click("Run backtest");
  expect(await screen.findByRole("alert")).toHaveTextContent(/valid dates/);
});

it("preserves the previous comparison on bad inputs or failed downloads, then restores the last good setup", async () => {
  const request = install();
  const first = render(<Backtest/>);
  await screen.findByRole("slider");
  edit("Portfolio 1 weight 1", "90");
  click("Run backtest");
  expect(await screen.findByRole("alert")).toHaveTextContent(/100%/);
  expect(request).toHaveBeenCalledTimes(4);
  edit("Portfolio 1 weight 1", "100");
  edit("Portfolio 1 ticker 1", "bad");
  click("Run backtest");
  expect(await screen.findByRole("alert")).toHaveTextContent("No history for BAD.");
  expect(table()).toHaveTextContent("Berkshire");
  edit("Portfolio 1 ticker 1", "msft");
  edit("Portfolio 1 name", "Tech");
  click("Run backtest");
  await within(table()).findByText("Tech");
  first.unmount();
  render(<Backtest/>);
  expect(screen.getByLabelText("Portfolio 1 ticker 1")).toHaveValue("MSFT");
  expect(await screen.findByRole("table", {name:"Portfolio comparison"})).toHaveTextContent("Tech");
});

it("fills the chosen ticker without submitting the portfolio", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("slider");
  const field = screen.getByLabelText("Portfolio 1 ticker 1");
  edit("Portfolio 1 ticker 1", "tesl");
  fireEvent.click(screen.getByRole("option", {name: /TSLA Tesla/}));
  expect(field).toHaveValue("TSLA");
  edit("Portfolio 1 ticker 1", "Apple");
  fireEvent.keyDown(field, {key: "Enter"});
  expect(field).toHaveValue("AAPL");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(request).toHaveBeenCalledTimes(4);
});

it("supports adding, equalizing and removing allocations without changing the other portfolios", async () => {
  const request = install();
  render(<Backtest/>);
  await screen.findByRole("slider");
  click("Add portfolio");
  edit("Portfolio 3 ticker 1","voo");
  const third = within(screen.getByRole("region",{name:"Portfolio 3"}));
  fireEvent.click(third.getByRole("button", {name:"Add holding"}));
  edit("Portfolio 3 ticker 2","bnd");
  fireEvent.click(third.getByRole("button", {name:"Equal weight"}));
  expect(screen.getByLabelText("Portfolio 3 weight 2")).toHaveValue(50);
  click("Run backtest");
  expect(await within(table()).findByText("Portfolio 3")).toBeVisible();
  expect(request).toHaveBeenCalledTimes(5);
  expect(request).toHaveBeenCalledWith("/api/backtest/VOO", expect.anything());
  click("Remove Portfolio 3");
  click("Run backtest");
  await screen.findByRole("button", {name:"Run backtest"});
  expect(within(table()).queryByText("Portfolio 3")).toBeNull();
  expect(screen.getByLabelText("Portfolio 2 weight 1")).toHaveValue(60);
});

it("splits residual hundredths and handles leap-day presets", () => {
  const assets = ["A","B","C"].map(symbol => ({symbol, weight:""}));
  expect(equalWeights(assets).map(h => h.weight)).toEqual(["33.34","33.33","33.33"]);
  expect(yearsBefore("2024-02-29", 1)).toBe("2023-02-28");
});

it.each([true,false])("shows recovery time and preserves results if Treasury data is unavailable (available=%s)", async available => {
  const request = vi.fn(async (url: string) => {
    if (url.endsWith("rates/treasury")) {
      if (!available) throw new Error("No rates");
      return {ok:true, json:async () => ({rates:[{date:"2026-02-04",value:0}]})};
    }
    const prices = [100,80,100].map((value,i) => ({date:"2026-02-0"+(4+i), value}));
    return {ok:true, json:async () => ({symbol:url.split("/").at(-1),prices})};
  });
  vi.stubGlobal("fetch",request);
  render(<Backtest/>);
  const comparison = within(await screen.findByRole("table", {name:"Portfolio comparison"}));
  expect(comparison.getByText("Max drawdown")).toBeVisible();
  expect(comparison.getByText("Recovery time")).toBeVisible();
  expect(comparison.getByText("Sharpe ratio")).toBeVisible();
  expect(comparison.getAllByText("1 day")).toHaveLength(2);
  const first = comparison.getByRole("row", {name:/Berkshire/});
  await waitFor(() => expect(first.lastChild).toHaveTextContent(available ? "1.25" : "—"));
  expect(screen.queryByRole("alert")).toBeNull();
  click("Annual returns");
  expect(screen.getByRole("table",{name:"Calendar year comparison"})).toBeVisible();
  expect(request).toHaveBeenCalledTimes(4);
});
