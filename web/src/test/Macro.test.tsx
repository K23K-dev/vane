import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "../App";

const monthly = [["2024-11-01", 1], ["2025-09-01", 2], ["2025-10-01", 3], ["2025-11-01", 4]];
const snapshot = {
  as_of: "2025-12-15T12:00:00Z", stale: false,
  series: {
    cpi: [["2024-11-01", 2.4], ["2025-09-01", 2.8], ["2025-11-01", 3.1]],
    core: monthly, unemployment: monthly, payrolls: monthly, fedfunds: monthly,
    treasury2y: monthly, treasury10y: monthly, m2_growth: monthly, m2: monthly,
    gdp: [["2025-04-01", 1.7], ["2025-07-01", 2.1]], production: monthly,
    sahm: monthly, spread: monthly, recession: [["2025-09-01", 1]],
  },
};

function openMacro() {
  const fetchMock = vi.fn((path: string) => Promise.resolve(Response.json(
    path === "/api/macro" ? snapshot : {indicators: [], sectors: [], warnings: [], as_of: snapshot.as_of}
  )));
  vi.stubGlobal("fetch", fetchMock);
  window.history.replaceState({}, "", "/?view=macro");
  render(<App/>);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState({}, "", "/");
});

it("keeps one focused chart and shares one request across indicators, ranges and tab changes", async () => {
  const user = userEvent.setup();
  const requests = openMacro();
  expect(await screen.findAllByRole("slider")).toHaveLength(1);
  const indicators = within(screen.getByRole("region", {name: "Macro indicators"}));
  expect(indicators.getAllByRole("button")).toHaveLength(13);
  expect(document.querySelectorAll(".macro-band")).toHaveLength(1);
  expect(document.querySelector(".macro-peer-line")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Compare with Core CPI"}));
  expect(document.querySelector(".macro-peer-line")).toBeNull();
  await user.click(screen.getByRole("button", {name: "Recessions"}));
  expect(document.querySelector(".macro-band")).toBeNull();
  await user.click(screen.getByRole("button", {name: "1Y"}));
  expect(screen.getByText("1Y median")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Payrolls"}));
  expect(screen.getByRole("slider", {name: "Payrolls history"})).toHaveAttribute("aria-valuetext", "Nov 2025, +4K");
  expect(requests.mock.calls.map(([path]) => path)).toEqual(["/api/macro"]);
  await user.click(screen.getByRole("link", {name: "Market"}));
  await user.click(screen.getByRole("link", {name: "Macro"}));
  expect(await screen.findAllByRole("slider")).toHaveLength(1);
  expect(requests.mock.calls.filter(([path]) => path === "/api/macro")).toHaveLength(1);
});

it("aligns the cursor by month, leaves gaps and places GDP at quarter end", async () => {
  openMacro();
  const cpi = await screen.findByRole("slider", {name: "CPI history"});
  const inflation = within(screen.getByRole("region", {name: "Macro trend"}));
  expect(inflation.getByText("Previous month").nextElementSibling).toHaveTextContent("—");
  expect(inflation.getByText("Year ago").nextElementSibling).toHaveTextContent("2.40%");
  fireEvent.keyDown(cpi, {key: "ArrowLeft"});
  expect(cpi).toHaveAttribute("aria-valuetext", "Oct 2025, no reading");
  expect(screen.getByRole("button", {name: "Unemployment"})).toHaveAccessibleDescription("Oct 2025, 3.00%");
  const gdp = screen.getByRole("button", {name: "Real GDP"});
  expect(gdp).toHaveAccessibleDescription("Q3 2025, 2.10%");
  fireEvent.keyDown(cpi, {key: "ArrowLeft"});
  fireEvent.keyDown(cpi, {key: "ArrowLeft"});
  expect(gdp).toHaveAccessibleDescription("Q2 2025, 1.70%");
  fireEvent.keyDown(cpi, {key: "Escape"});
  expect(cpi).toHaveAttribute("aria-valuetext", "Nov 2025, 3.10%");
});

it("compares rates without mixing units and uses quarterly changes for GDP", async () => {
  const user = userEvent.setup();
  openMacro();
  await user.click(await screen.findByRole("button", {name: "10Y Treasury"}));
  expect(screen.getByRole("button", {name: "Compare with 2Y Treasury"})).toHaveTextContent("4.00%");
  expect(screen.getByText("+1.00 pp MoM")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Real GDP"}));
  expect(screen.getByText("+0.40 pp QoQ")).toBeVisible();
  expect(screen.queryByRole("button", {name: /Compare with/})).toBeNull();
  const gdp = screen.getByRole("slider");
  fireEvent.keyDown(gdp, {key: "ArrowLeft"});
  expect(gdp).toHaveAttribute("aria-valuetext", "Q2 2025, 1.70%");
  fireEvent.keyDown(gdp, {key: "End"});
  expect(gdp).toHaveAttribute("aria-valuetext", "Q3 2025, 2.10%");
  await user.click(screen.getByRole("button", {name: "Sahm rule"}));
  expect(screen.getByText("Rule threshold").nextElementSibling).toHaveTextContent("0.50 pp");
});

it("retains the last valid readings on a failed refresh and clears the warning on recovery", async () => {
  const requests = openMacro();
  const user = userEvent.setup();
  const chart = await screen.findByRole("slider", {name: "CPI history"});
  const refresh = screen.getByRole("button", {name: "Refresh macro data"});
  requests.mockResolvedValueOnce(Response.json({...snapshot, series: {}}));
  await user.click(refresh);
  expect(await screen.findByRole("status")).toHaveTextContent("Refresh failed");
  expect(chart).toBeVisible();
  await user.click(refresh);
  expect(screen.queryByRole("status")).toBeNull();
});
