import {fireEvent, render, screen, within} from "@testing-library/react";
import {expect, it, vi} from "vitest";
import App from "../../App";

const edit = (name: string, value: string) =>
  fireEvent.change(screen.getByRole("spinbutton", {name}), {target: {value}});
const click = (name: string) => fireEvent.click(screen.getByRole("button", {name}));

it("projects without a data request and recomputes goal dates in today's dollars", async () => {
  vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  window.history.replaceState({}, "", "/?view=projection");
  render(<App/>);
  await screen.findByRole("slider", {name: "Projected balances"});
  edit("Starting balance", "1000");
  edit("Monthly deposit", "0");
  edit("Annual inflation", "7");
  edit("Time horizon", "1");
  edit("Target balance", "1070");
  const plot = screen.getByRole("slider", {name: "Projected balances"});
  const goal = within(screen.getByRole("region", {name: "Time to goal"}));
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Dec 2027, Base $1,070.00"));
  expect(goal.getByText("Dec 2027")).toBeVisible();
  fireEvent.keyDown(plot, {key: "PageDown"});
  expect(plot).toHaveAttribute("aria-valuenow", "0");
  fireEvent.keyDown(plot, {key: "ArrowRight"});
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Jan 2027"));
  fireEvent.keyDown(plot, {key: "End"});
  click("Today’s dollars");
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Base $1,000.00"));
  expect(goal.getAllByText("Not reached")).toHaveLength(3);
  edit("Target in today’s dollars", "1000");
  expect(goal.getAllByText("Today")).toHaveLength(3);
  expect(request).not.toHaveBeenCalled();
});

it("caps the slider and typed time horizon at 50 years", async () => {
  window.history.replaceState({}, "", "/?view=projection");
  render(<App/>);
  const slider = await screen.findByRole("slider", {name: "Projection years"});
  expect(slider).toHaveAttribute("max", "50");
  fireEvent.change(slider, {target: {value: "50"}});
  expect(screen.getByLabelText("Time horizon")).toHaveValue(50);
  edit("Time horizon", "51");
  expect(screen.getByText("Enter 1 to 50 whole years.")).toBeVisible();
  expect(screen.getByRole("slider", {name: "Projected balances"})).toHaveAttribute("aria-valuemax", "600");
});

it("keeps the last valid chart while editing, then resets to the example", async () => {
  window.history.replaceState({}, "", "/?view=projection");
  render(<App/>);
  await screen.findByRole("slider", {name: "Projected balances"});
  click("5Y");
  const plot = screen.getByRole("slider", {name: "Projected balances"});
  const previous = plot.getAttribute("aria-valuetext");
  expect(plot).toHaveAttribute("aria-valuemax", "60");
  edit("Lower case", "12");
  expect(screen.getByRole("alert")).toHaveTextContent(/last valid/);
  expect(plot).toHaveAttribute("aria-valuetext", previous);
  edit("Lower case", "-3");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(plot).not.toHaveAttribute("aria-valuetext", previous);
  click("Reset");
  expect(screen.getByRole("slider", {name: "Projected balances"})).toHaveAttribute("aria-valuemax", "240");
  expect(screen.getByLabelText("Lower case")).toHaveValue(4);
});
