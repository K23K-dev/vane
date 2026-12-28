import {fireEvent, render, screen, waitFor} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {expect, it, vi} from "vitest";
import Projection from "../features/projection/Projection";
import {allocate} from "../features/projection/portfolio";
import OptionsMonitor from "../features/options/OptionsMonitor";
import FractalStudy from "../features/cycles/FractalStudy";

it("restores the chosen price-only match when reopening a Cycles link", () => {
  window.history.replaceState({}, "", "/?view=cycles");
  const rates = new Map<number, number>();
  const history = [2018, 2019, 2020, 2021, 2022, 2023, 2026].flatMap(year => {
    rates.set(year * 12 + 4, 3).set(year * 12 + 10, year === 2023 ? 2.5 : 3.5);
    const day = new Date(Date.UTC(year, 11, 16));
    return Array.from({length: 65}, (_, i) => {
      while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() - 1);
      const date = day.toISOString().slice(0, 10);
      day.setUTCDate(day.getUTCDate() - 1);
      return {date, open: 164 - i, high: 166 - i, low: 163 - i, value: 165 - i};
    }).reverse();
  });
  const app = <FractalStudy history={history} fedFunds={rates}/>;
  const first = render(app);
  fireEvent.click(screen.getByText("Price only"));
  fireEvent.click(screen.getByRole("button", {name: /Dec 15, 2023/}));
  expect(window.location.search).toContain("match=2023-12-15");
  const activeMatch = () => screen.getByRole("button", {name: /Dec.*20\d\d/, pressed: true}).textContent;
  expect(activeMatch()).toContain("Dec 15, 2023");
  first.unmount();
  render(app);
  expect(activeMatch()).toContain("Dec 15, 2023");
  expect(screen.getByRole("button", {name: "Price only", pressed: true})).toBeVisible();
  fireEvent.click(screen.getByText("Price + rates"));
  expect(activeMatch()).toContain("Dec 16, 2022");
  expect(new URLSearchParams(window.location.search).get("match")).toBe("2022-12-16");
  expect(new URLSearchParams(window.location.search).has("rank")).toBe(false);
});

function prices(symbol: string) {
  return Response.json({symbol, prices: [
    {date: "2021-12-10", value: 100}, {date: "2026-12-10", value: 125},
  ]});
}

it("cancels an unsubmitted ticker without reallocating the portfolio", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("fetch", async (url: string) => prices(url.split("/").at(-1)!));
  render(<Projection/>);
  await screen.findByRole("slider", {name: "Projected balances"});
  await user.click(screen.getByRole("button", {name: "Add holding"}));
  await user.type(screen.getByRole("combobox", {name: "Ticker 3"}), "AAPL");
  await user.click(screen.getByRole("button", {name: "Cancel holding"}));
  expect(screen.queryByLabelText("Weight for AAPL")).toBeNull();
  expect(screen.getByLabelText("Weight for VOO")).toHaveValue(50);
  expect(screen.getByLabelText("Weight for JAAA")).toHaveValue(50);
});

it("preserves custom proportions to within one basis point when adding a holding", () => {
  const rows = [
    {symbol: "VOO", weight: "66.66"}, {symbol: "JAAA", weight: "0.01"},
    {symbol: "AAPL", weight: "33.33"},
  ];
  const weights = allocate(rows, "MSFT").map(row => Number(row.weight));
  expect(weights.reduce((sum, w) => sum + w, 0)).toBeCloseTo(100, 6);
  expect(weights.every(w => w > 0)).toBe(true);
  const target = [49.995, 0.0075, 24.9975, 25];
  weights.forEach((w, i) => expect(Math.abs(w - target[i])).toBeLessThanOrEqual(0.010001));
});

it("allows Reset to recover the default forecast after a transient price failure", async () => {
  let offline = true;
  vi.stubGlobal("fetch", async (url: string) => {
    const symbol = url.split("/").at(-1)!;
    if (symbol === "VOO" && offline) {
      return Response.json({detail: "Feed offline"}, {status: 503});
    }
    return prices(symbol);
  });
  render(<Projection/>);
  await screen.findByText(/Feed offline/);
  offline = false;
  fireEvent.click(screen.getByRole("button", {name: "Reset"}));
  await waitFor(() => expect(screen.queryByText(/Feed offline/)).toBeNull());
  expect(await screen.findByRole("slider", {name: "Projected balances"})).toBeVisible();
});

it("does not silently substitute a different strike when opening a missing pin", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2030-10-16T16:00:00Z"));
  const expiry = "2030-11-15";
  const first = {strike: 475, symbol: "QQQ301115P00475000", bid: 4.9, ask: 5.1};
  const second = {...first, strike: 480, symbol: "QQQ301115P00480000", bid: 6, ask: 6.2};
  let puts = [first, second];
  vi.stubGlobal("fetch", async () => Response.json({
    ticker: "QQQ", expiry, expirations: [expiry], spot: 500, dte: 30, puts,
    fetched_at: "2030-10-16T16:00:00Z", quote_as_of: null,
  }));
  const view = <OptionsMonitor side="put" onStrategy={vi.fn()}/>;
  const mounted = render(view);
  fireEvent.click(await screen.findByRole("button", {name: "Select $480 put"}));
  fireEvent.click(screen.getByRole("button", {name: "Pin contract"}));
  mounted.unmount();
  puts = [first];
  render(view);
  await screen.findByRole("button", {name: "Select $475 put"});
  expect(screen.getByText(/Pinned strike unavailable/)).toBeVisible();
  expect(screen.queryByRole("button", {name: "Open"})).toBeNull();
  expect(screen.queryByRole("heading", {name: "QQQ $475 put"})).toBeNull();
  expect(screen.queryByRole("slider", {name: "QQQ price at expiration"})).toBeNull();
  puts = [first, second];
  fireEvent.click(screen.getByRole("button", {name: "Refresh"}));
  expect(await screen.findByRole("heading", {name: "QQQ $480 put"})).toBeVisible();
  expect(screen.getByRole("button", {name: "Pinned", pressed: true})).toBeVisible();
  expect(screen.queryByText(/Pinned strike unavailable/)).toBeNull();
});
