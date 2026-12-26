import { expect, it } from "vitest";
import { dateTicks } from "../../charts/axes";

it("labels each year at the corresponding date on a multi-decade chart", () => {
  const start = Date.parse("1995-09-29");
  const end = Date.parse("2026-12-24");
  const ticks = dateTicks(start, end);
  expect(ticks[2].label).toBe("2006");
  for (const {label, left} of ticks) {
    const date = new Date(start + (end - start) * left / 100);
    expect(label).toBe(String(date.getUTCFullYear()));
  }
});

it("keeps both endpoints without repeating year labels across leap years", () => {
  const ticks = dateTicks(Date.parse("2020-01-01"), Date.parse("2025-01-01"));
  expect(ticks[0]).toEqual({label: "2020", left: 0});
  expect(ticks.at(-1)).toEqual({label: "2025", left: 100});
  expect(new Set(ticks.map(tick => tick.label)).size).toBe(ticks.length);
});
