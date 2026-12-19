import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import TechnicalChart from "../../features/technicals/TechnicalChart";
import Technicals from "../../features/technicals/Technicals";
import type { Bar } from "../../features/technicals/types";

function chart(ticker: string, prices: Bar[], completed_session = prices.at(-1)?.date, refresh_at = "2099-01-01T21:15:00Z") {
  return Response.json({ticker, company_name: "Fund", prices, completed_session, refresh_at});
}

// Deliberately include more than 5 × 252 weekdays and two partial months.
function history() {
  const bars: Bar[] = [];
  for (let day = Date.parse("2020-01-15"); day <= Date.parse("2025-01-14"); day += 86_400_000) {
    const date = new Date(day);
    if (date.getUTCDay() % 6 === 0) continue;
    bars.push({date: date.toISOString().slice(0, 10), open: 100, high: 101, low: 99, close: 100});
  }
  return bars;
}

async function refocusAt(time: string) {
  vi.setSystemTime(new Date(time));
  await act(async () => { window.dispatchEvent(new Event("focus")); });
}

it("flags a missing close, retries when due and stops after the late candle arrives", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2025-01-14T21:15:00Z"));
  const prices = history().slice(-3);
  const request = vi.fn()
    .mockResolvedValueOnce(chart("QQQ", prices.slice(0, 2), "2025-01-14", "2025-01-14T21:20:00Z"))
    .mockResolvedValueOnce(chart("QQQ", prices));
  vi.stubGlobal("fetch", request);
  render(<Technicals onSymbolChange={() => {}}/>);
  expect(await screen.findByText(/Latest available close Jan 13, 2025/)).toBeVisible();
  await refocusAt("2025-01-14T21:17:00Z");
  expect(request).toHaveBeenCalledTimes(1);
  await refocusAt("2025-01-14T21:20:00Z");
  await waitFor(() => expect(screen.getByRole("img").querySelectorAll(".market-candles rect")).toHaveLength(3));
  expect(screen.queryByRole("status")).toBeNull();
  await refocusAt("2025-01-14T22:00:00Z");
  expect(request).toHaveBeenCalledTimes(2);
});

it("keeps old history labeled without repeatedly polling a suspended ticker", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2025-01-14T21:15:00Z"));
  const request = vi.fn(async () => chart("ABT", history().slice(0, 2), "2025-01-14", "2025-01-15T21:15:00Z"));
  vi.stubGlobal("fetch", request);
  render(<Technicals symbol="ABT" onSymbolChange={() => {}}/>);
  expect(await screen.findByText(/Latest available close Jan 16, 2020/)).toBeVisible();
  await refocusAt("2025-01-15T15:30:00Z");
  expect(request).toHaveBeenCalledTimes(1);
});

it.each([404, 200])("does not keep querying an unknown or empty listing (%i)", async status => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2025-01-14T21:15:00Z"));
  const request = vi.fn(async () => status === 404 ? Response.json({detail: "Ticker not found"}, {status})
    : chart("ABT", [], "2025-01-14"));
  vi.stubGlobal("fetch", request);
  render(<Technicals symbol="ABT" onSymbolChange={() => {}}/>);
  expect(await screen.findByRole("alert")).toHaveTextContent(status === 404 ? "Ticker not found" : "Not enough daily prices");
  await refocusAt("2025-01-14T22:00:00Z");
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", {name: "Try again"}));
  await screen.findByRole("alert");
  expect(request).toHaveBeenCalledTimes(2);
});

it("retains candles with only adjustment rounding on the high and low", async () => {
  const prices = [
    {date: "2024-05-01", open: 99, high: 100 - 1e-9, low: 99 + 1e-9, close: 100, volume: 1000},
    {date: "2024-05-02", open: 101, high: 101 - 1e-14, low: 100 + 1e-14, close: 100, volume: 1000},
  ];
  vi.stubGlobal("fetch", async () => chart("ABT", prices));
  render(<Technicals symbol="ABT" onSymbolChange={() => {}}/>);
  const plot = await screen.findByRole("img");
  expect(plot.querySelectorAll(".market-candles rect")).toHaveLength(2);
  expect(screen.getByRole("group", {name: "Candle prices"})).toHaveTextContent("O101.00H101.00L100.00C100.00");
});

it.each([{low: 100.000001}, {high: 99.999999}])("rejects a wick inside the body beyond rounding tolerance %o", async invalid => {
  const prices = history().slice(0, 2);
  Object.assign(prices[0], invalid);
  vi.stubGlobal("fetch", async () => chart("ABT", prices));
  render(<Technicals symbol="ABT" onSymbolChange={() => {}}/>);
  expect(await screen.findByRole("alert")).toHaveTextContent("gaps or invalid prices");
  expect(screen.queryByRole("img")).toBeNull();
});

it("opens the full history from a developing setup and weekly candles from an old daily setup", async () => {
  const prices = history();
  const flag = [100,104,108,112,116,120,118,117,115,116];
  function place(index: number, closes: number[]) {
    closes.forEach((close, i) => Object.assign(prices[index + i], {open: close, close, high: close + 1, low: close - 1}));
  }
  place(55, [...flag, 122]);
  place(prices.length - flag.length, flag);
  const request = vi.fn(async () => chart("QQQ", prices));
  vi.stubGlobal("fetch", request);
  render(<Technicals onSymbolChange={() => {}}/>);
  const ranges = within(await screen.findByRole("group", {name: "Chart range"}));
  expect(screen.getByRole("img", {name: /daily candlesticks with Bull flag/})).toBeVisible();
  expect(ranges.queryByRole("button", {pressed: true})).toBeNull();
  const filter = screen.getByRole("combobox", {name: "Filter patterns"});
  fireEvent.click(filter);
  fireEvent.click(screen.getByRole("option", {name: "Double top"}));
  expect(screen.getByText("No matching setups in this history.")).toBeVisible();
  fireEvent.click(filter);
  const flags = screen.getByRole("option", {name: "Bull flag"});
  expect(flags).toHaveAccessibleDescription("2");
  fireEvent.click(flags);
  expect(screen.getByRole("button", {name: /Bull flag Forming/, pressed: true})).toBeVisible();
  fireEvent.click(ranges.getByText("5Y"));
  expect(ranges.getByText("5Y")).toHaveAttribute("aria-pressed", "true");
  const monthly = screen.getByRole("img", {name: /monthly candlesticks with trendlines/});
  expect(monthly.querySelectorAll(".market-candles rect")).toHaveLength(61);
  expect(screen.getByText("Jan 2020")).toBeVisible();
  expect(screen.getByText("Jan 2025")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: /Bull flag Breakout/}));
  expect(screen.getByRole("img", {name: /daily candlesticks with Bull flag/})).toBeVisible();
  expect(screen.getByText("$122.00")).toBeVisible();
  fireEvent.click(ranges.getByText("3Y"));
  const weekly = screen.getByRole("img", {name: /weekly candlesticks with trendlines/});
  expect(screen.getByText("Weekly · adj.")).toBeVisible();
  fireEvent.keyDown(weekly, {key: "Home"});
  expect(screen.getByText("Jan 14, 2022", {selector: ".market-cursor time"})).toBeVisible();
  fireEvent.keyDown(weekly, {key: "ArrowRight"});
  expect(screen.getByText("Jan 17 – Jan 21, 2022", {selector: ".market-cursor time"})).toBeVisible();
  fireEvent.keyDown(weekly, {key: "End"});
  expect(screen.getByText("Jan 13 – Jan 14, 2025", {selector: "time"})).toBeVisible();
  fireEvent.click(ranges.getByText("1Y"));
  expect(screen.getByRole("img").querySelectorAll(".market-candles rect")).toHaveLength(252);
  expect(screen.getByText("Daily · adj.")).toBeVisible();
  expect(request).toHaveBeenCalledTimes(1);
});

it("aligns grouped OHLC, changes, crosshair and trendline contacts with the displayed months", () => {
  const bars = history();
  bars[0].open = 95;
  bars[0].low = 94;
  bars[1].low = 88;
  bars[2].high = 112;
  bars[32].high = 111;
  bars[32].close = 110;
  for (const date of ["2022-07-08", "2023-07-10", "2024-07-11"]) {
    bars.find(b => b.date === date)!.low = 95;
  }
  const {container} = render(<TechnicalChart bars={bars} ticker="QQQ" sessions={bars.length}/>);
  const chart = screen.getByRole("img");
  const wicks = chart.querySelectorAll(".market-candles line");
  const cursor = () => parseFloat(container.querySelector<HTMLElement>(".market-crosshair")!.style.left);
  vi.stubGlobal("PointerEvent", MouseEvent);
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(10, 0, 610, 400));
  fireEvent.pointerMove(chart, {clientX: 10});
  expect(screen.getByText("Jan 15 – Jan 31, 2020", {selector: "time"})).toBeVisible();
  expect(screen.getByRole("group", {name: "Candle prices"})).toHaveTextContent("Monthly · adj.O95.00H112.00L88.00C100.00");
  expect(cursor()).toBeCloseTo(Number(wicks[0].getAttribute("x1")) / 10);
  fireEvent.keyDown(chart, {key: "ArrowRight"});
  expect(screen.getByText("Feb 3 – Feb 28, 2020", {selector: "time"})).toBeVisible();
  expect(screen.getByText("+10.00%")).toBeVisible();
  expect(cursor()).toBeCloseTo(Number(wicks[1].getAttribute("x1")) / 10);
  fireEvent.pointerMove(chart, {clientX: 620});
  expect(screen.getByText("Jan 1 – Jan 14, 2025", {selector: "time"})).toBeVisible();
  expect(cursor()).toBeCloseTo(Number(wicks[60].getAttribute("x1")) / 10);
  const touches = container.querySelectorAll<HTMLElement>(".ta-touch");
  expect(touches).toHaveLength(3);
  expect(parseFloat(touches[0].style.left)).toBeCloseTo(Number(wicks[30].getAttribute("x1")) / 10);
  expect(parseFloat(touches[0].style.top)).toBeCloseTo(Number(wicks[30].getAttribute("y2")) / 4);
  expect(chart.querySelector(".ta-line line")).toHaveAttribute("x1", wicks[30].getAttribute("x1"));
});
