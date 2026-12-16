import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { Indicator } from "../../lib/market";
import { marginSeries } from "../../charts/MarginDebt";
import MarketHistory from "../../charts/MarketHistory";

afterEach(cleanup);

const history = Array.from({length: 134}, (_, i) => ({
  date: new Date(Date.UTC(2015, i + 1, 0)).toISOString().slice(0, 10),
  value: i === 133 ? 1.2e12 : 1e12,
}));
const debt: Indicator = {
  id: "margin_debt", label: "Margin debt", source: "FINRA", source_url: "https://www.finra.org",
  unit: "usd", value: 1.2e12, history, change: 2e11, change_pct: 20, note: null, as_of: "2026-02-28",
};
const spy = {...debt, id: "spy", source: "Yahoo Finance", history: [
  {date: "2025-02-28", value: 100}, {date: "2026-02-26", value: 120},
  {date: "2026-02-27", value: 107}, {date: "2026-03-02", value: 150},
]};

it("uses calendar months and ranks annual growth strictly against the previous ten complete years", () => {
  const {readings} = marginSeries(history, spy.history);
  expect(readings.get("2025-12-31")?.rank).toBeNull();
  expect(readings.get("2026-01-31")?.rank).toBe(0);
  const last = readings.get("2026-02-28")!;
  expect(last.annual).toBeCloseTo(20);
  expect(last.spy).toBeCloseTo(7);
  expect(last.rank).toBe(100);
});

it("leaves gaps for missing months without substituting an older price or ranking a partial decade", () => {
  const sparse = marginSeries(history.filter(p => p.date !== "2024-01-31"), spy.history.slice(1));
  expect(sparse.readings.get("2024-02-29")?.monthly).toBeNull();
  expect(sparse.readings.get("2025-01-31")?.annual).toBeNull();
  expect(sparse.readings.get("2026-02-28")).toMatchObject({rank: null, spy: null});
});

it("keeps monthly readings and percentiles in sync when switching periods, points and chart modes", () => {
  const {container} = render(<MarketHistory indicator={debt} spy={spy}/>);
  const stats = screen.getByLabelText("Annual growth comparison");
  expect(stats).toHaveTextContent("+13.00 pp");
  expect(container.querySelector("path.margin-spy")).not.toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "1Y"}));
  expect(stats).toHaveTextContent("100%");
  fireEvent.keyDown(screen.getByRole("img"), {key: "ArrowLeft"});
  expect(stats).toHaveTextContent("10Y percentile0%");
  expect(screen.getByText("Jan 2026", {selector: ".market-reading span"})).toBeVisible();
  expect(screen.getByText("Jan 2026", {selector: "time"})).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "Balance"}));
  expect(container.querySelector("path.margin-spy")).toBeNull();
  expect(container.querySelector(".market-reading")).toHaveTextContent("$1.20T+20.00% MoM");
  expect(screen.getByRole("link", {name: "FINRA"})).toBeVisible();
});

it("continues to show borrowing growth if SPY is unavailable", () => {
  render(<MarketHistory indicator={debt}/>);
  expect(screen.getByLabelText("Annual growth comparison")).toHaveTextContent("Debt YoY+20.00%SPY YoY—Growth gap—");
});
