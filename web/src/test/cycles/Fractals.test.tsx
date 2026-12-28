import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import FractalStudy from "../../features/cycles/FractalStudy";
import { findFractals, laterReturn, rateDirection } from "../../features/cycles/fractals";
import type { Observation } from "../../lib/market";

function sessions(through: string, count: number, scale = 1) {
  const points: Observation[] = [];
  const day = new Date(through);
  for (let i = count - 1; i >= 0; i--) {
    while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() - 1);
    points.push({date: day.toISOString().slice(0, 10), open: (100 + i) * scale, high: (102 + i) * scale,
      low: (99 + i) * scale, value: (101 + i) * scale});
    day.setUTCDate(day.getUTCDate() - 1);
  }
  return points.reverse();
}

it("cuts off complete patterns relative to the latest session, including the baseline close", () => {
  const history = ["1994-02-25", "1994-02-28", "1994-03-01", "2024-02-28", "2024-02-29"]
    .map(date => ({date, value: 100}));
  expect(findFractals(history, 1).matches.map(m => m.end)).toEqual([2]);
  const straddling = [...sessions("1997-01-15", 64), ...sessions("2026-12-16", 64)];
  expect(findFractals(straddling, 63).matches).toHaveLength(0);
});

it("searches across calendar dates within 30 years even for an old same-date link", () => {
  window.history.replaceState({}, "", "/?view=cycles&history=all&scope=season&year=1941");
  const history = ["1941-12-16", "1971-12-16", "2018-07-16", "2026-12-16"].flatMap(date => sessions(date, 65))
    .map(({date, value}) => ({date, value}));
  render(<FractalStudy history={history}/>);
  expect(screen.queryByRole("button", {name: /All years|Last 30 years|Same date|Any date/})).toBeNull();
  expect(screen.getByText("Match rank").nextElementSibling).toHaveTextContent("of 1");
  expect(screen.queryByRole("button", {name: /1941|1971/})).toBeNull();
  expect(screen.getByRole("button", {name: /Jul 16, 2018/, pressed: true})).toBeVisible();
});

it("shows only the five closest matches and falls back to the first for a lower-ranked link", () => {
  window.history.replaceState({}, "", "/?view=cycles&match=2018-12-14");
  const history = [2018, 2019, 2020, 2021, 2022, 2023, 2026].flatMap(year => sessions(year + "-12-16", 65));
  render(<FractalStudy history={history}/>);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.getAllByRole("button", {name: /Dec \d+, 20/})).toHaveLength(5);
  expect(screen.queryByRole("button", {name: /2018/})).toBeNull();
  expect(screen.getByRole("button", {name: /2023/, pressed: true})).toBeVisible();
  expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", expect.stringContaining("2023"));
  expect(screen.getByText("Match rank").nextElementSibling).toHaveTextContent("#1 of 6");
  expect(screen.getByRole("status")).toHaveTextContent("Showing Dec 15, 2023");
  expect(new URLSearchParams(window.location.search).get("match")).toBe("2023-12-15");
});

it("waits for the rate ranking before replacing a linked match", () => {
  window.history.replaceState({}, "", "/?view=cycles&match=2018-12-14");
  const history = [2018, 2019, 2020, 2021, 2022, 2023, 2026].flatMap(year => sessions(year + "-12-16", 65));
  const rates = new Map([[2018 * 12 + 4, 2], [2018 * 12 + 10, 3], [2026 * 12 + 4, 2], [2026 * 12 + 10, 3]]);
  const {rerender} = render(<FractalStudy history={history} ratesPending/>);
  expect(window.location.search).toContain("match=2018-12-14");
  rerender(<FractalStudy history={history} fedFunds={rates}/>);
  expect(screen.getByRole("button", {name: /Dec 14, 2018/, pressed: true})).toBeVisible();
  expect(window.location.search).toContain("match=2018-12-14");
});

it("compares scaled candles including wicks and rejects incomplete windows", () => {
  const first = sessions("2018-07-16", 64);
  const second = sessions("2019-12-16", 64);
  second[63].high! += 8;
  const history = [...first, ...second, ...sessions("2026-12-16", 64, 20)];
  const {matches, candles} = findFractals(history, 63);
  expect(candles).toBe(true);
  expect(matches.map(m => history[m.end].date)).toEqual(["2018-07-16", "2019-12-16"]);
  expect(matches[0].gap).toBeCloseTo(0);
  expect(matches[1].gap).toBeCloseTo(800 / 101 / Math.sqrt(4 * 63));
  delete first[63].high;
  expect(findFractals(history, 63).matches).toEqual([matches[1]]);
  delete history.at(-1)!.open;
  expect(findFractals(history, 63).candles).toBe(false);
});

it("classifies exactly six months of Fed funds through the last completed month", () => {
  const fedFunds = new Map<number, number>();
  const dec = 2025 * 12 + 11;
  fedFunds.set(dec - 6, 3.93).set(dec, 4.18).set(dec + 1, 0);
  expect(rateDirection("2026-01-31", fedFunds)).toBe("rising");
  fedFunds.set(dec, 3.68);
  expect(rateDirection("2026-01-01", fedFunds)).toBe("falling");
  fedFunds.set(dec, 3.69);
  expect(rateDirection("2026-01-01", fedFunds)).toBe("steady");
  fedFunds.set(dec - 7, 2).delete(dec - 6);
  expect(rateDirection("2026-01-01", fedFunds)).toBeUndefined();
});

it("keeps the visible selection when rate trends change its rank", async () => {
  window.history.replaceState({}, "", "/?view=cycles&match=2018-12-14");
  const fedFunds = new Map<number, number>();
  const history = [2018, 2020, 2021, 2026].flatMap(year => {
    fedFunds.set(year * 12 + 4, 3).set(year * 12 + 10, year === 2018 ? 2.5 : 3.5);
    return sessions(year + "-12-16", 65);
  });
  history[129].high! += 4;
  history[194].high! += 1;
  const {matches} = findFractals(history, 63, fedFunds);
  expect(matches.map(m => history[m.end].date.slice(0, 4))).toEqual(["2021", "2020", "2018"]);
  expect(matches[2].gap).toBe(0);
  const user = userEvent.setup();
  const {container} = render(<FractalStudy history={history} fedFunds={fedFunds}/>);
  expect(screen.getByRole("button", {name: "Price + rates"})).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", {name: /3 Dec 14, 2018/, pressed: true})).toBeVisible();
  expect(container.querySelector(".fractal-readings")).toHaveTextContent(/Rates rising.*Rates falling/);
  await user.click(screen.getByRole("button", {name: "Price only"}));
  expect(screen.getByRole("button", {name: /1 Dec 14, 2018/, pressed: true})).toBeVisible();
  expect(screen.getByText("Pattern gap").nextElementSibling).toHaveTextContent("0.00 pp");
});

it("shows each cursor date's rate trend without changing the match ranking", () => {
  const history = [...sessions("2018-12-14", 64), ...sessions("2019-03-14", 63), ...sessions("2026-12-24", 64)];
  const fedFunds = new Map([
    [2018 * 12 + 4, 1], [2018 * 12 + 10, 2], [2018 * 12 + 6, 2], [2019 * 12, 2],
    [2026 * 12 + 1, 3.88], [2026 * 12 + 7, 3.63], [2026 * 12 + 4, 3.63], [2026 * 12 + 10, 3.88],
  ]);
  render(<FractalStudy history={history} fedFunds={fedFunds}/>);
  const plot = screen.getByRole("slider");
  const current = screen.getByText("Current").parentElement!;
  const historical = screen.getByText("Historical").parentElement!;
  expect(current).toHaveTextContent(/Dec 24, 2026.*Rates rising/);
  expect(historical).toHaveTextContent(/Dec 14, 2018.*Rates rising/);
  vi.spyOn(plot, "getBoundingClientRect").mockReturnValue(new DOMRect(20, 0, 500, 200));
  fireEvent(plot, new MouseEvent("pointermove", {clientX: 20, bubbles: true}));
  expect(current).toHaveTextContent(/Sep \d+, 2026.*Rates falling/);
  expect(historical).toHaveTextContent(/Sep \d+, 2018.*Rates unavailable/);
  expect(screen.getByRole("button", {name: /Dec 14, 2018 Rates rising/, pressed: true})).toBeVisible();
  fireEvent.keyDown(plot, {key: "End"});
  expect(current).not.toHaveTextContent("Rates");
  expect(historical).toHaveTextContent(/Feb \d+, 2019.*Rates steady/);
  fireEvent.keyDown(plot, {key: "Escape"});
  expect(current).toHaveTextContent(/Dec 24, 2026.*Rates rising/);
});

it("ranks by the matched period alone, omitting any outcomes that touch the current window", () => {
  const history = [...sessions("2018-12-16", 64), ...sessions("2019-03-18", 63), ...sessions("2026-12-16", 64)];
  const original = findFractals(history, 63).matches[0];
  const {end} = original;
  expect(end).toBe(63);
  history[end + 21].value *= .01;
  delete history[end + 21].low;
  expect(findFractals(history, 63).matches[0]).toEqual(original);
  expect(laterReturn(history, end, 63, 21)).toBeLessThan(-90);
  expect(laterReturn(history, end, 63, 63)).toBeDefined();
  expect(laterReturn(history, end, 63, 64)).toBeUndefined();
});

it("de-duplicates adjacent matches and excludes self matches", () => {
  const history = sessions("2026-12-16", 420);
  const {matches} = findFractals(history, 63);
  expect(matches.length).toBeGreaterThan(1);
  matches.forEach(({end, gap}, i) => {
    expect(end).toBeLessThan(history.length - 1 - 63);
    expect(matches.slice(0, i).every(other => other.gap <= gap && Math.abs(other.end - end) >= 63)).toBe(true);
  });
  expect(findFractals(history, 252).matches).toEqual([]);
});

it("expands the historical continuation with the lookback on the same daily scale", async () => {
  window.history.replaceState({}, "", "/?view=cycles&period=1M");
  const user = userEvent.setup();
  const history = [...sessions("2018-12-16", 253), ...sessions("2019-06-14", 126), ...sessions("2026-12-16", 253)];
  const {container} = render(<FractalStudy history={history}/>);
  const lookback = within(screen.getByRole("group", {name: "Lookback"}));
  expect(lookback.queryByRole("button", {name: "1M"})).toBeNull();
  expect(lookback.getByRole("button", {name: "3M", pressed: true})).toBeVisible();
  for (const [period, before, after] of [["3M", 63, 42], ["6M", 126, 63], ["1Y", 252, 126]] as const) {
    await user.click(lookback.getByText(period));
    const plot = screen.getByRole("slider");
    expect(plot).toHaveAttribute("aria-valuenow", String(before));
    expect(plot).toHaveAttribute("aria-valuemax", String(before + after));
    expect(within(plot).getByText("+" + after)).toBeVisible();
  }
  expect(container.querySelector("footer")).toBeNull();
  expect(screen.getByText("2018 · +126 sessions").nextElementSibling).toHaveTextContent("-35.98%");
  expect(screen.getByRole("button", {name: "Compare candlesticks"})).toHaveAttribute("aria-pressed", "true");
  await user.click(screen.getByRole("button", {name: "Overlay lines"}));
  const plot = screen.getByRole("slider");
  expect(plot).toHaveAttribute("aria-valuemax", "378");
  const [, historical, extension] = plot.querySelectorAll("path.market-chart-line");
  expect(extension.getAttribute("d")!.split("L")[0].slice(1)).toBe(historical.getAttribute("d")!.split("L").at(-1));
  fireEvent.keyDown(plot, {key: "End"});
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Jun 14, 2019"));
});

it("stops the lookahead before the current pattern and labels the close-only fallback without a footer", () => {
  window.history.replaceState({}, "", "/?view=cycles&period=1Y");
  const history = [...sessions("2018-12-16", 253), ...sessions("2019-01-04", 15), ...sessions("2026-12-16", 253)];
  delete history.at(-1)!.high;
  const {container} = render(<FractalStudy history={history}/>);
  const plot = screen.getByRole("slider", {name: /matching daily closes only/});
  expect(plot).toHaveAttribute("aria-valuemax", "267");
  expect(within(plot).getByText("+15")).toBeVisible();
  expect(screen.getByText("2018 · +126 sessions").nextElementSibling).toHaveTextContent("—");
  fireEvent.keyDown(plot, {key: "End"});
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringContaining("Jan 4, 2019"));
  expect(container.querySelector("footer")).toBeNull();
});

it("defaults to prices without current rate data and keeps the same match between lines and candles", async () => {
  window.history.replaceState({}, "", "/?view=cycles&match=2018-12-14");
  const fedFunds = new Map([[2018 * 12 + 4, 1.5], [2018 * 12 + 10, 2]]);
  const user = userEvent.setup();
  const history = [...sessions("2014-12-16", 65), ...sessions("2018-12-16", 65), ...sessions("2026-12-16", 65)];
  history[129].low! -= 4;
  const {container} = render(<FractalStudy history={history} fedFunds={fedFunds}/>);
  expect(screen.getByRole("button", {name: /2 Dec 14, 2018/, pressed: true})).toBeVisible();
  expect(screen.getByRole("button", {name: "Price only"})).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", {name: "Price + rates"})).toBeDisabled();
  await user.click(screen.getByRole("button", {name: "Overlay lines"}));
  expect(container.querySelectorAll(".market-candles")).toHaveLength(0);
  await user.click(screen.getByRole("button", {name: "Compare candlesticks"}));
  const plot = screen.getByRole("slider");
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringMatching(/Dec 16, 2026.*Dec 14, 2018/));
  expect(container.querySelectorAll(".market-candles")).toHaveLength(2);
  fireEvent.keyDown(plot, {key: "ArrowLeft"});
  expect(plot).toHaveAttribute("aria-valuetext", expect.stringMatching(/Dec 15, 2026.*Dec 13, 2018/));
  await user.click(screen.getByRole("button", {name: /Dec 16, 2014/}));
  expect(screen.getByRole("button", {name: /1 Dec 16, 2014/, pressed: true})).toBeVisible();
  expect(window.location.search).toBe("?view=cycles&match=2014-12-16");
  await user.click(within(screen.getByRole("group", {name: "Lookback"})).getByText("1Y"));
  expect(window.location.search).toBe("?view=cycles&period=1Y");
  expect(screen.getByRole("status")).toHaveTextContent("No earlier");
});
