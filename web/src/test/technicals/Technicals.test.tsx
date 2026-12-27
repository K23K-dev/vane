import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import App from "../../App";
import TechnicalChart from "../../features/technicals/TechnicalChart";
import Technicals from "../../features/technicals/Technicals";
import type { Bar } from "../../features/technicals/types";

function chart(ticker: string, prices: Bar[], completed_session = prices.at(-1)?.date, refresh_at = "2099-01-01T21:15:00Z") {
  return Response.json({ticker, company_name: "Fund", prices, completed_session, refresh_at});
}

// Deliberately include more than 5 × 252 weekdays and two partial weeks.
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

it("selects REMX by exact ticker from the keyboard before requesting its chart", async () => {
  const user = userEvent.setup();
  const prices = history().slice(-3);
  const load = vi.fn().mockResolvedValueOnce(chart("QQQ", prices)).mockResolvedValueOnce(chart("REMX", prices));
  vi.stubGlobal("fetch", load);
  window.history.replaceState({}, "", "/?view=technicals");
  render(<App/>);
  await screen.findByRole("img");
  const input = screen.getByRole("combobox", {name: "Stock or ETF ticker"});
  await user.clear(input);
  await user.keyboard("remx{ArrowDown}");
  const match = screen.getByRole("option", {name: /REMX .*Rare Earth/i, selected: true});
  expect(input).toHaveAttribute("aria-activedescendant", match.id);
  expect(load).toHaveBeenCalledTimes(1);
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("heading", {name: /REMX Fund/})).toBeVisible();
  expect(window.location.search).toBe("?view=technicals&symbol=REMX");
  expect(load.mock.calls.map(([url]) => url)).toEqual(["/api/chart/QQQ?range=5y", "/api/chart/REMX?range=5y"]);
});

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

it("keeps the original breakout assessment separate from its later failure", async () => {
  const prices = history().slice(-80);
  for (const bar of prices) bar.volume = 1000;
  const closes = [100,104,108,112,116,120,118,117,115,116,125,118];
  closes.forEach((close, i) => Object.assign(prices[prices.length - closes.length + i], {
    open: close, close, high: close + 1, low: close - 1, volume: i === 10 ? 1850 : i >= 6 ? 600 : 1000,
  }));
  vi.stubGlobal("fetch", async () => chart("QQQ", prices));
  render(<Technicals onSymbolChange={() => {}}/>);
  fireEvent.click(await screen.findByRole("button", {name: /Bull flag Breakout.*Strong/}));
  const quality = within(screen.getByRole("group", {name: "Setup quality"}));
  expect(quality.getByText("Strong breakout")).toBeVisible();
  expect(quality.getByText("Clear fit")).toBeVisible();
  expect(quality.getByText("1.85×")).toBeVisible();
  expect(quality.getByText("0.60×")).toHaveTextContent("Contracted");
  expect(quality.getByText("Aligned")).toBeVisible();
  expect(quality.getByText(/ ATR$/)).toBeVisible();
  expect(quality.getByText("Failed break")).toBeVisible();
  expect(quality.getByText("Jan 14, 2025")).toHaveAttribute("datetime", "2025-01-14");
});

function flagHistory(...breakouts: number[]) {
  const prices = history();
  const flag = [100,104,108,112,116,120,118,117,115,116];
  function place(offset: number, closes: number[]) {
    closes.forEach((close, i) => Object.assign(prices[prices.length - offset + i], {
      open: close, close, high: close + 1, low: close - 1,
    }));
  }
  for (const offset of breakouts) place(offset, [...flag, 122]);
  place(flag.length, flag);
  return prices;
}

it("shows trend and volume once for a strong forming setup", async () => {
  const prices = flagHistory().slice(-80);
  for (const bar of prices) bar.volume = 1000;
  for (const bar of prices.slice(-4)) bar.volume = 600;
  vi.stubGlobal("fetch", async () => chart("QQQ", prices));
  render(<Technicals onSymbolChange={() => {}}/>);
  const quality = within(await screen.findByRole("group", {name: "Setup quality"}));
  expect(quality.getByText("Aligned")).toBeVisible();
  expect(quality.getByText("Contracted")).toBeVisible();
  expect(quality.queryByText(/Trend aligned|Volume contracted/)).toBeNull();
});

it("shows five recent results after filtering and keeps developing setups separate", async () => {
  const prices = flagHistory(240, 208, 176, 144, 112, 80, 48);
  vi.stubGlobal("fetch", async () => chart("QQQ", prices));
  render(<Technicals onSymbolChange={() => {}}/>);
  fireEvent.click(await screen.findByRole("button", {name: "1Y"}));
  fireEvent.click(screen.getByRole("combobox", {name: "Filter patterns"}));
  fireEvent.click(screen.getByRole("option", {name: "Bull flag"}));
  expect(screen.getByRole("button", {name: /Bull flag Forming/})).toBeVisible();
  const past = screen.getAllByRole("button", {name: /Bull flag Breakout/});
  expect(past).toHaveLength(5);
  expect(past[0].querySelector("time")).toHaveAttribute("datetime", prices.at(-38)!.date);
});

it("matches setups to the active chart window and candle interval", async () => {
  const prices = flagHistory(90);
  const request = vi.fn(async () => chart("QQQ", prices));
  vi.stubGlobal("fetch", request);
  render(<Technicals onSymbolChange={() => {}}/>);
  const ranges = within(await screen.findByRole("group", {name: "Chart range"}));
  expect(screen.getByRole("img", {name: /daily candlesticks with Bull flag/})).toBeVisible();
  const quality = within(screen.getByRole("group", {name: "Setup quality"}));
  expect(quality.getByText("Volume vs 20D").nextElementSibling).toHaveTextContent("—");
  expect(quality.getByText("Setup volume").nextElementSibling).toHaveTextContent("—");
  expect(quality.queryByText("Break distance")).toBeNull();
  expect(ranges.getByRole("button", {pressed: true})).toHaveTextContent("6M");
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
  expect(screen.queryByRole("group", {name: "Setup quality"})).toBeNull();
  expect(ranges.getByText("5Y")).toHaveAttribute("aria-pressed", "true");
  const fiveYears = screen.getByRole("img", {name: /weekly candlesticks with trendlines/});
  expect(fiveYears.querySelectorAll(".market-candles rect")).toHaveLength(262);
  expect(screen.getByText("Jan 2020")).toBeVisible();
  expect(screen.getByText("Jan 2025")).toBeVisible();
  expect(screen.queryByRole("button", {name: /Bull flag Breakout/})).toBeNull();
  fireEvent.click(ranges.getByText("3M"));
  expect(screen.queryByRole("button", {name: /Bull flag Breakout/})).toBeNull();
  fireEvent.click(ranges.getByText("6M"));
  fireEvent.click(screen.getByRole("button", {name: /Bull flag Breakout/}));
  const daily = screen.getByRole("img", {name: /daily candlesticks with Bull flag/});
  expect(daily.querySelectorAll(".market-candles rect")).toHaveLength(126);
  expect(screen.getByText("$122.00")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "Zoom to setup"}));
  expect(daily.querySelectorAll(".market-candles rect")).toHaveLength(38);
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

it("keeps the weekly range and partial last week until explicitly zooming into a setup", async () => {
  const prices = history();
  // A weekly flag outside the last three years and another inside that range.
  const closes = [100,104,108,112,116,120,118,117,115,116,125];
  for (const week of [45, 225]) {
    closes.forEach((close, i) => {
      const monday = (week + i) * 5 - 2;
      for (const bar of prices.slice(monday, monday + 5)) {
        Object.assign(bar, {open: close, high: close + 1, low: close - 1, close});
      }
    });
  }
  vi.stubGlobal("fetch", async () => chart("QQQ", prices));
  render(<Technicals onSymbolChange={() => {}}/>);
  const ranges = within(await screen.findByRole("group", {name: "Chart range"}));
  const candles = () => screen.getByRole("img").querySelectorAll(".market-candles rect");
  const results = () => screen.getAllByRole("button", {name: /Bull flag Breakout/});
  fireEvent.click(ranges.getByText("3Y"));
  expect(results()).toHaveLength(1);
  fireEvent.click(ranges.getByText("5Y"));
  expect(results()).toHaveLength(2);
  const positions = () => Array.from(candles(), candle => [candle.getAttribute("x"), candle.getAttribute("y")]);
  const overview = positions();
  fireEvent.click(results()[0]);
  const plot = screen.getByRole("img", {name: /weekly candlesticks with Bull flag/});
  expect(positions()).toEqual(overview);
  expect(screen.getByText("$125.00")).toBeVisible();
  fireEvent.keyDown(plot, {key: "End"});
  expect(screen.getByText("Jan 13 – Jan 14, 2025", {selector: ".market-cursor time"})).toBeVisible();
  const zoom = () => fireEvent.click(screen.getByRole("button", {name: "Zoom to setup"}));
  zoom();
  expect(candles().length).toBeLessThan(262);
  expect(screen.getByText("Weekly · adj.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "Full range"}));
  expect(candles()).toHaveLength(262);
  expect(results()[0]).toHaveAttribute("aria-pressed", "true");
  zoom();
  fireEvent.click(results()[1]);
  expect(results()[1]).toHaveAttribute("aria-pressed", "true");
  expect(candles()).toHaveLength(262);
  expect(ranges.getByText("5Y")).toHaveAttribute("aria-pressed", "true");
});

it("aligns grouped OHLC, changes, crosshair and trendline contacts with the displayed weeks", () => {
  const bars = history();
  bars[0].open = 95;
  bars[0].low = 94;
  bars[1].low = 88;
  bars[2].high = 112;
  bars[7].high = 111;
  bars[7].close = 110;
  // The first bar is a Wednesday. Every fifth bar is a Wednesday in the next week.
  for (const week of [201, 226, 251]) bars[week * 5].low = 95;
  const {container} = render(<TechnicalChart bars={bars} ticker="QQQ" visibleBars={bars.length} interval="Weekly"/>);
  const chart = screen.getByRole("img");
  const wicks = chart.querySelectorAll(".market-candles line");
  const cursor = () => parseFloat(container.querySelector<HTMLElement>(".market-crosshair")!.style.left);
  vi.stubGlobal("PointerEvent", MouseEvent);
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(10, 0, 610, 400));
  fireEvent.pointerMove(chart, {clientX: 10});
  expect(screen.getByText("Jan 15 – Jan 17, 2020", {selector: "time"})).toBeVisible();
  expect(screen.getByRole("group", {name: "Candle prices"})).toHaveTextContent("Weekly · adj.O95.00H112.00L88.00C100.00");
  expect(cursor()).toBeCloseTo(Number(wicks[0].getAttribute("x1")) / 10);
  fireEvent.keyDown(chart, {key: "ArrowRight"});
  expect(screen.getByText("Jan 20 – Jan 24, 2020", {selector: "time"})).toBeVisible();
  expect(screen.getByText("+10.00%")).toBeVisible();
  expect(cursor()).toBeCloseTo(Number(wicks[1].getAttribute("x1")) / 10);
  fireEvent.pointerMove(chart, {clientX: 620});
  expect(screen.getByText("Jan 13 – Jan 14, 2025", {selector: "time"})).toBeVisible();
  expect(cursor()).toBeCloseTo(Number(wicks[261].getAttribute("x1")) / 10);
  const touches = container.querySelectorAll<HTMLElement>(".ta-touch");
  expect(touches).toHaveLength(3);
  expect(parseFloat(touches[0].style.left)).toBeCloseTo(Number(wicks[201].getAttribute("x1")) / 10);
  expect(parseFloat(touches[0].style.top)).toBeCloseTo(Number(wicks[201].getAttribute("y2")) / 4);
  expect(chart.querySelector(".ta-line line")).toHaveAttribute("x1", wicks[201].getAttribute("x1"));
});
