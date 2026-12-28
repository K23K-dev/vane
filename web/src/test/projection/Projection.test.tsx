import {fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {expect, it, vi} from "vitest";
import App from "../../App";
import * as publicFunds from "../../features/backtest/publicFunds";
import {allocate} from "../../features/projection/portfolio";

const edit = (name: string, value: string) =>
  fireEvent.change(screen.getByRole("spinbutton", {name}), {target: {value}});
const click = (name: string) => fireEvent.click(screen.getByRole("button", {name}));

async function openProjection() {
  vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
  const request = vi.fn(async (url: string) => {
    const symbol = url.split("/").at(-1);
    const [fiveYear, oneYear] = symbol === "VOO" ? [1.10, 1.12] : symbol === "JAAA" ? [1.02, 1.03] : [1.08, 1.06];
    return Response.json({symbol, prices: [
      {date: "2021-12-10", value: 100 / fiveYear ** 5},
      {date: "2025-12-10", value: 100 / oneYear},
      {date: "2026-12-10", value: 100},
    ]});
  });
  vi.stubGlobal("fetch", request);
  window.history.replaceState({}, "", "/?view=projection");
  render(<App/>);
  await screen.findByRole("slider", {name: "Projected balances"}, {timeout: 4000});
  await waitFor(() => {
    expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(10);
    expect(screen.getByLabelText("Projected CAGR for JAAA")).toHaveValue(2);
  });
  return request;
}

it("uses the individual rates and recomputes goal dates in today's dollars", async () => {
  const request = await openProjection();
  edit("Projected CAGR for VOO", "7");
  edit("Projected CAGR for JAAA", "7");
  edit("Starting balance", "1000");
  edit("Monthly deposit", "0");
  edit("Annual inflation", "7");
  edit("Time horizon", "1");
  edit("Target balance", "1070");
  const plot = screen.getByRole("slider", {name: "Projected balances"});
  const goal = within(screen.getByRole("region", {name: "Time to goal"}));
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Dec 2027, Balance $1,070.00"));
  expect(goal.getByText("Dec 2027")).toBeVisible();
  fireEvent.keyDown(plot, {key: "PageDown"});
  expect(plot).toHaveAttribute("aria-valuenow", "0");
  fireEvent.keyDown(plot, {key: "ArrowRight"});
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Jan 2027"));
  fireEvent.keyDown(plot, {key: "End"});
  click("Today’s dollars");
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Balance $1,000.00"));
  expect(goal.getByText("Not reached")).toBeVisible();
  edit("Target in today’s dollars", "1000");
  expect(goal.getByText("Today")).toBeVisible();
  expect(request.mock.calls.map(([url]) => url).sort()).toEqual(["/api/backtest/JAAA", "/api/backtest/VOO"]);
});

it("keeps the balance, contributions, loss and CAGR distinct as the chart selection changes", async () => {
  await openProjection();
  edit("Starting balance", "1000");
  edit("Monthly deposit", "0");
  edit("Time horizon", "1");
  edit("Projected CAGR for VOO", "-10");
  edit("Projected CAGR for JAAA", "-10");
  const chart = within(screen.getByRole("region", {name: "Portfolio growth"}));
  const values = () => chart.getAllByRole("definition").map(item => item.textContent);
  expect(values()).toEqual(["$900", "$1,000", "-$100", "-10.00%"]);
  expect(chart.getByText("Loss")).toBeVisible();
  fireEvent.keyDown(chart.getByRole("slider"), {key: "Home"});
  expect(values()).toEqual(["$1,000", "$1,000", "$0", "-10.00%"]);
  click("Show balances by ticker");
  expect(values()).toEqual(["$900", "$450", "$450", "-10.00%"]);
});

it("uses the rebalancing menu only when there are multiple holdings", async () => {
  await openProjection();
  const menu = screen.getByRole("combobox", {name: "Rebalance"});
  fireEvent.click(menu);
  fireEvent.click(screen.getByRole("option", {name: "Quarterly"}));
  expect(menu).toHaveTextContent("Quarterly");
  click("Remove JAAA");
  expect(menu).toBeDisabled();
  expect(menu).toHaveTextContent("Never");
  expect(screen.queryByRole("group", {name: "Display"})).toBeNull();
  expect(screen.getByRole("slider", {name: "Projected balances"})).toBeVisible();
});

it("caps the slider and typed time horizon at 50 years", async () => {
  await openProjection();
  const slider = screen.getByRole("slider", {name: "Projection years"});
  expect(slider).toHaveAttribute("max", "50");
  fireEvent.change(slider, {target: {value: "50"}});
  expect(screen.getByLabelText("Time horizon")).toHaveValue(50);
  edit("Time horizon", "51");
  expect(screen.getByText("Enter 1 to 50 whole years.")).toBeVisible();
  expect(screen.getByRole("slider", {name: "Projected balances"})).toHaveAttribute("aria-valuemax", "600");
});

it("keeps full and shorter history dates in the CAGR tooltips only", async () => {
  await openProjection();
  const dates = "Dec 10, 2021 – Dec 10, 2026";
  expect(screen.queryByRole("button", {name: "About CAGR"})).toBeNull();
  expect(screen.queryAllByText(dates)).toHaveLength(0);
  expect(screen.getByRole("button", {name: "Following historical CAGR for VOO"}))
    .toHaveAttribute("title", expect.stringContaining(dates));
  fireEvent.click(within(screen.getByRole("group", {name: "Historical period"})).getByRole("button", {name: "10Y"}));
  expect(screen.queryByText(/Dec 10, 2021/)).toBeNull();
  expect(screen.getByText("Past CAGR")).toBeInTheDocument();
  const rate = screen.getByRole("button", {name: "Following historical CAGR for JAAA"});
  expect(rate).toHaveAttribute("title", expect.stringContaining(dates));
  expect(rate).toHaveTextContent(/^2\.00%$/);
  expect(rate.querySelector("svg, sup")).toBeNull();
});

it("keeps archive dates in the tooltip and allows manual rates without a private price feed", async () => {
  vi.spyOn(publicFunds, "hosted", "get").mockReturnValue(true);
  const request = vi.fn(async (url: string) => {
    const symbol = url.split("/").at(-1)!.replace(".json", "");
    const year = symbol === "VOO" ? 2017 : 2026;
    return Response.json({symbol, prices: [
      {date: (year - 5) + "-11-10", value: 100}, {date: year + "-11-10", value: 120},
    ]});
  });
  vi.stubGlobal("fetch", request);
  window.history.replaceState({}, "", "/?view=projection");
  render(<App/>);
  await screen.findByRole("slider", {name: "Projected balances"});
  expect(screen.getByLabelText("Weight for VOO")).toHaveValue(50);
  expect(screen.getByLabelText("Weight for JAAA")).toHaveValue(50);
  expect(screen.getByLabelText("Projected CAGR for JAAA")).toHaveValue(0);
  expect(screen.getByText("Custom")).toBeVisible();
  expect(await screen.findByRole("button", {name: "Following historical CAGR for VOO"}))
    .toHaveAttribute("title", expect.stringMatching(/Archive .*Nov 10, 2017/));
  expect(screen.queryByText(/Nov 10, 2017/)).toBeNull();
  const second = screen.getByRole("combobox", {name: "Ticker 2"});
  fireEvent.change(second, {target: {value: "ABT"}});
  fireEvent.submit(second.closest("form")!);
  await screen.findByText(/ABT needs a projected CAGR/);
  edit("Projected CAGR for ABT", "5");
  expect(screen.queryByRole("alert")).toBeNull();
  click("Show balances by ticker");
  expect(screen.getByRole("slider", {name: "Projected balances"}))
    .toHaveAttribute("aria-valuetext", expect.stringContaining("ABT $"));
  expect(request.mock.calls.map(([url]) => url)).toEqual(["/data/history/VOO.json"]);
});

it("keeps the last valid chart while editing, then resets to the example", async () => {
  await openProjection();
  click("30Y");
  const plot = screen.getByRole("slider", {name: "Projected balances"});
  const previous = plot.getAttribute("aria-valuetext");
  expect(plot).toHaveAttribute("aria-valuemax", "360");
  edit("Projected CAGR for VOO", "51");
  expect(screen.getByRole("alert")).toHaveTextContent(/last valid/);
  expect(plot).toHaveAttribute("aria-valuetext", previous);
  edit("Projected CAGR for VOO", "-3");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(plot).not.toHaveAttribute("aria-valuetext", previous);
  click("Remove JAAA");
  click("Reset");
  expect(screen.getByLabelText("Weight for VOO")).toHaveValue(50);
  expect(screen.getByLabelText("Weight for JAAA")).toHaveValue(50);
  expect(await screen.findByRole("slider", {name: "Projected balances"})).toHaveAttribute("aria-valuemax", "240");
  await waitFor(() => expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(10));
});

it("keeps overrides separate from the history period and relinks an individual ticker", async () => {
  const request = await openProjection();
  expect(screen.getByLabelText("Weight for VOO")).toHaveValue(50);
  expect(screen.getByLabelText("Weight for JAAA")).toHaveValue(50);
  edit("Projected CAGR for VOO", "4");
  const history = within(screen.getByRole("group", {name: "Historical period"}));
  fireEvent.click(history.getByRole("button", {name: "1Y"}));
  expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(4);
  expect(screen.getByLabelText("Projected CAGR for JAAA")).toHaveValue(3);
  expect(screen.getByRole("button", {name: "Use historical CAGR for VOO"})).toHaveTextContent("12.00%");
  click("Use historical CAGR for VOO");
  expect(screen.getByLabelText("Projected CAGR for VOO")).toHaveValue(12);
  expect(screen.getByLabelText("Time horizon")).toHaveValue(20);
  expect(request).toHaveBeenCalledTimes(2);
});

it("keeps a new ticker in draft on Tab and commits it on Enter", async () => {
  const user = userEvent.setup();
  const request = await openProjection();
  click("Add holding");
  const input = screen.getByRole("combobox", {name: "Ticker 3"});
  await user.type(input, "AAPL");
  await user.tab();
  expect(screen.getByRole("button", {name: "Cancel holding"})).toHaveFocus();
  expect(request).toHaveBeenCalledTimes(2);
  await user.tab({shift: true});
  await user.keyboard("{Enter}");
  await waitFor(() => expect(screen.getByLabelText("Projected CAGR for AAPL")).toHaveValue(8));
  expect(request).toHaveBeenCalledTimes(3);
});

it("keeps small positions positive at both ends of the portfolio", () => {
  const rows = [
    {symbol: "VOO", weight: "0.001"}, {symbol: "JAAA", weight: "99.998", custom: "4"},
    {symbol: "AAPL", weight: "0.001"},
  ];
  const added = allocate(rows, "MSFT");
  expect(added.map(row => row.weight)).toEqual(["0.01", "74.98", "0.01", "25"]);
  expect(added[1].custom).toBe("4");
  expect(allocate(rows).map(row => row.weight)).toEqual(["0.01", "99.98", "0.01"]);
});

it("adds a ticker by name, shows its projected balance and restores weights on removal", async () => {
  const request = await openProjection();
  click("Add holding");
  fireEvent.change(screen.getByRole("combobox", {name: "Ticker 3"}), {target: {value: "Apple"}});
  fireEvent.click(screen.getByRole("option", {name: /^AAPL\b/}));
  await waitFor(() => expect(screen.getByLabelText("Projected CAGR for AAPL")).toHaveValue(8));
  expect(screen.getByLabelText("Weight for AAPL")).toHaveValue(33.33);
  expect(request.mock.calls.map(([url]) => url).sort()).toEqual([
    "/api/backtest/AAPL", "/api/backtest/JAAA", "/api/backtest/VOO",
  ]);
  click("Show balances by ticker");
  expect(screen.getByRole("slider", {name: "Projected balances"}))
    .toHaveAttribute("aria-valuetext", expect.stringContaining("AAPL $"));
  const display = within(screen.getByRole("group", {name: "Display"}));
  expect(display.getAllByRole("button")).toHaveLength(2);
  click("Growth chart");
  expect(display.getByRole("button", {name: "Growth chart"})).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("slider", {name: "Projected balances"}))
    .not.toHaveAttribute("aria-valuetext", expect.stringContaining("AAPL $"));
  click("Remove AAPL");
  // Normalizing the rounded three-way split can move a weight by a basis point.
  expect(Number((screen.getByLabelText("Weight for VOO") as HTMLInputElement).value)).toBeCloseTo(50, 1);
  expect(Number((screen.getByLabelText("Weight for JAAA") as HTMLInputElement).value)).toBeCloseTo(50, 1);
  expect(screen.queryByLabelText("Projected CAGR for AAPL")).toBeNull();
});
