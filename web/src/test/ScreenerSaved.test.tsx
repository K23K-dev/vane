import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { MarketMenu } from "../features/screener/ScreenTools";

function expectBuiltInListsOnly() {
  expect(screen.queryByRole("button", {name: /custom list/i})).toBeNull();
  expect(screen.getByRole("dialog")).not.toHaveTextContent(/switching lists clears filters/i);
}

it("switches markets without offering saved screens or changing existing presets", async () => {
  const user = userEvent.setup();
  const chooseScope = vi.fn();
  const key = "vane.screener.presets.stock.v1";
  const saved = JSON.stringify([{name: "Watch later", scope: "AAPL,MSFT"}]);
  localStorage.setItem(key, saved);
  render(<MarketMenu asset="stock" scope="" chooseScope={chooseScope}/>);
  await user.click(screen.getByRole("button", {name: "Market"}));
  expectBuiltInListsOnly();
  expect(screen.getByRole("button", {name: "S&P 500"})).toBeVisible();
  expect(screen.queryByText("Watch later")).toBeNull();
  expect(screen.queryByRole("button", {name: /Save screen|Open screen|Download results|Import data/})).toBeNull();
  await user.click(screen.getByRole("button", {name: "Nasdaq-100"}));
  expect(chooseScope).toHaveBeenCalledWith("nasdaq100");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(localStorage.getItem(key)).toBe(saved);
});

it("offers the US ETF directory without custom lists or stock indexes", async () => {
  const user = userEvent.setup();
  const chooseScope = vi.fn();
  render(<MarketMenu asset="etf" scope="" chooseScope={chooseScope}/>);
  await user.click(screen.getByRole("button", {name: "Market"}));
  expectBuiltInListsOnly();
  expect(screen.queryByRole("button", {name: "Nasdaq-100"})).toBeNull();
  await user.click(screen.getByRole("button", {name: "US ETFs All exchanges"}));
  expect(chooseScope).toHaveBeenCalledWith("");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps Treasury and corporate bond lists without the filter warning", async () => {
  const user = userEvent.setup();
  const chooseScope = vi.fn();
  render(<MarketMenu asset="bond" scope="" chooseScope={chooseScope}/>);
  await user.click(screen.getByRole("button", {name: "Bond market"}));
  expectBuiltInListsOnly();
  expect(screen.getByRole("button", {name: /^Treasuries/})).toHaveAttribute("aria-pressed", "true");
  await user.click(screen.getByRole("button", {name: /^HYG holdings/}));
  expect(chooseScope).toHaveBeenCalledWith("HYG");
  expect(screen.queryByRole("dialog")).toBeNull();
});
