import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { expirationPosition } from "../../features/options/options";
import Payoff from "../../features/options/Payoff";

function renderCall(basis: number) {
  const { pnlAt, breakeven } = expirationPosition(105, 2, basis);
  render(<Payoff ticker="AAPL" spot={100} strike={105} pnlAt={pnlAt} breakeven={breakeven}/>);
  return screen.getByRole("slider", { name: "AAPL price at expiration" });
}

it("joins both sides of a covered call payoff at break-even and caps gains above the strike", () => {
  const chart = renderCall(102);
  expect(screen.queryByText("AAPL price at expiration")).toBeNull();
  expect(screen.getByText("AAPL at expiration")).toBeVisible();
  expect(chart).toHaveAttribute("aria-valuetext", "$100.00, profit / loss $0");
  const cross = chart.querySelector(".pm-guide")!.getAttribute("x1");
  const zero = chart.querySelector(".pm-zero")!.getAttribute("y1");
  const losses = chart.querySelector(".pm-loss-line")!.getAttribute("points")!;
  const gains = chart.querySelector(".pm-payout-line")!.getAttribute("points")!;
  expect(losses.split(" ").at(-1)).toBe(cross + "," + zero);
  expect(gains.split(" ")[0]).toBe(cross + "," + zero);
  fireEvent.keyDown(chart, { key: "PageDown" });
  expect(chart).toHaveAttribute("aria-valuetext", "$99.00, profit / loss −$100");
  fireEvent.keyDown(chart, { key: "End" });
  expect(chart.getAttribute("aria-valuetext")).toContain("profit / loss +$500");
  fireEvent.blur(chart);
  expect(chart).toHaveAttribute("aria-valuenow", "100");
});

it.each([
  { basis: 110, color: "pm-loss-line", cap: "−$300" },
  { basis: 1, color: "pm-payout-line", cap: "+$10,600" },
])("shows only the applicable color when basis is $basis and break-even is unreachable", ({ basis, color, cap }) => {
  const chart = renderCall(basis);
  expect(chart.querySelector(".pm-guide")).toBeNull();
  expect(chart.querySelectorAll("polyline")).toHaveLength(1);
  expect(chart.querySelector("polyline")).toHaveClass(color);
  expect(chart.querySelector("svg")!.innerHTML).not.toMatch(/NaN|Infinity/);
  fireEvent.keyDown(chart, { key: "End" });
  expect(chart.getAttribute("aria-valuetext")).toContain("profit / loss " + cap);
});

it("keeps decimal break-evens exact without rounding away half-cent fills", () => {
  const exact = expirationPosition(510, 2.07, 512.07);
  expect(exact.breakeven).toBe(510);
  expect(exact.bestPnl).toBe(0);
  expect(exact.pnlAt(525)).toBe(0);
  expect(expirationPosition(510, 2.075, 512.07).bestPnl).toBeCloseTo(.50, 8);
  const loss = expirationPosition(510, 2.065, 512.07);
  expect(loss.breakeven).toBeNull();
  expect(loss.bestPnl).toBeCloseTo(-.50, 8);
});

it("keeps a zero-dollar cap neutral with no artificial gain segment", () => {
  const chart = renderCall(107);
  fireEvent.keyDown(chart, { key: "End" });
  expect(chart.getAttribute("aria-valuetext")).toContain("profit / loss $0");
  expect(chart.querySelector(".pm-payout-line")).toBeNull();
  expect(chart.querySelector(".pm-point")).toHaveClass("pm-point", { exact: true });
});
