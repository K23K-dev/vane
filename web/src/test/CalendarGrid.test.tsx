import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import CalendarGrid from "../components/CalendarGrid";

afterEach(cleanup);
const button = (name: string) => screen.getByRole("button", {name});
const key = (key: string, shiftKey = false) => fireEvent.keyDown(document.activeElement!, {key, shiftKey});
function open(value: string) {
  const select = vi.fn();
  render(<CalendarGrid value={value} min="1900-01-01" max="2026-12-12" onChange={select}/>);
  return select;
}

it("jumps to a historical year and month before selecting a leap day", () => {
  const select = open("2016-12-12");
  expect(button("December 12, 2016")).toHaveFocus();
  fireEvent.click(button("Choose year"));
  fireEvent.click(button("Next 12 years"));
  fireEvent.click(button("2020"));
  fireEvent.click(button("February"));
  expect(button("February 12, 2020")).toHaveFocus();
  expect(select).not.toHaveBeenCalled();
  fireEvent.click(button("February 29, 2020"));
  expect(select).toHaveBeenCalledWith("2020-02-29");
});

it("keeps keyboard focus in bounds across months and leap years", () => {
  open("2024-01-31");
  key("PageDown");
  expect(button("February 29, 2024")).toHaveFocus();
  key("PageDown", true);
  expect(button("February 28, 2025")).toHaveFocus();
  key("ArrowRight");
  expect(button("March 1, 2025")).toHaveFocus();
  key("ArrowUp");
  key("Home");
  expect(button("February 16, 2025")).toHaveFocus();
  key("End");
  expect(button("February 22, 2025")).toHaveFocus();
});

it.each(["", "1900-01-01"])("opens %s on the latest date, disabling future dates", value => {
  const select = open(value);
  key("ArrowRight");
  expect(button("December 12, 2026")).toHaveFocus();
  expect(button("December 13, 2026")).toBeDisabled();
  expect(button("Next month")).toBeDisabled();
  fireEvent.click(button("Choose year"));
  expect(button("2027")).toBeDisabled();
  expect(button("Next 12 years")).toBeDisabled();
  expect(select).not.toHaveBeenCalled();
});
