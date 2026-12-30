import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import MarketHistory from "../../charts/MarketHistory";
import {monthCandles} from "../../charts/monthBars";
import type { Indicator } from "../../lib/market";

type Symbol = "spy" | "qqq" | "btc";
const last = "2026-03-31";
const flat = {open: 100, high: 101, low: 99, value: 100};

function fixture(id: Symbol) {
  // A year of $100 closes warms both daily averages. Only the last day moves.
  const history = Array.from({length: 365}, (_, i) => new Date(Date.UTC(2025, 3, i + 1)))
    .filter(day => id === "btc" || ![0, 6].includes(day.getUTCDay()))
    .map(day => ({date: day.toISOString().slice(0, 10), ...flat}));
  Object.assign(history.at(-1)!, {high: 120, value: 120});
  const indicator: Indicator = {
    id, label: id.toUpperCase(), unit: "usd", value: 120, as_of: last, history,
    change: 20, change_pct: 20, source: "Fixture", source_url: "/fixture", note: null,
  };
  // One month back from March 31 is February 28, including the weekend for BTC.
  const times = id === "btc" ? ["00:00", "04:00", "08:00", "12:00", "16:00", "20:00"]
    : ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"];
  const bars = history.filter(p => p.date >= "2026-02-28")
    .flatMap(({date}) => times.map(start => ({date, start, ...flat})));
  Object.assign(bars.at(-2)!, {high: 111, value: 110});
  // The hourly source stops short of the settled daily price.
  Object.assign(bars.at(-1)!, {open: 110, high: 112, low: 109, value: 111});
  return {indicator, bars};
}

it("falls back to daily slots when a Bitcoin day is missing from both feeds", () => {
  const {indicator, bars} = fixture("btc");
  const daily = indicator.history.filter(p => p.date >= "2026-02-28" && p.date !== "2026-03-05");
  expect(monthCandles(daily, bars.filter(row => row.date !== "2026-03-05"), true, 300)).toBeUndefined();
});

async function openMonth(id: Symbol, feed: "ok" | "gap" | "offline" = "ok") {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(last + "T22:30:00Z"));
  const {indicator, bars} = fixture(id);
  if (feed === "gap") bars.splice(10, 1);
  const fetch = vi.fn(async () => feed === "offline"
    ? Response.json({}, {status: 404}) : Response.json({bars}));
  vi.stubGlobal("fetch", fetch);
  render(<MarketHistory indicator={indicator}/>);
  expect(fetch).not.toHaveBeenCalled();
  await act(async () => { fireEvent.click(screen.getByRole("button", {name: "1M"})); });
  expect(fetch).toHaveBeenCalledWith("/api/market/month-bars/" + id, expect.anything());
  return screen.getByRole("img");
}

it.each(["spy", "qqq", "btc"] as const)("shows real intraday candles and daily averages on %s 1M", async id => {
  const btc = id === "btc";
  const plot = await openMonth(id);
  expect(plot).toHaveAccessibleName(btc ? /4h candlesticks/ : /1h candlesticks/);
  expect(plot.querySelectorAll("rect")).toHaveLength(btc ? 32 * 6 : 22 * 7);
  const reading = document.querySelector(".market-reading");
  const short = screen.getByRole("button", {name: /50-day/});
  const long = screen.getByRole("button", {name: /200-day/});
  expect(reading).toHaveTextContent(btc ? "$120.00+20.00% 24h" : "$120.00+20.00% 1D");
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
  expect(short).toHaveTextContent(btc ? "$100.40" : "$100.78");
  expect(long).toHaveTextContent(btc ? "$100.10" : "$100.20");

  fireEvent.keyDown(plot, {key: "End"});
  expect(reading).toHaveTextContent(btc ? "20:00 UTC" : "15:30 ET");
  expect(screen.getByLabelText("Candle prices")).toHaveTextContent("O110.00H120.00L109.00C120.00");
  fireEvent.keyDown(plot, {key: "ArrowLeft"});
  expect(reading).toHaveTextContent(btc ? "16:00 UTC" : "14:30 ET");
  expect(screen.getByLabelText("Candle prices")).toHaveTextContent("O100.00H111.00L99.00C110.00");
  // Only the current candle's $110 contributes to today's average, never the later $120.
  expect(short).toHaveTextContent(btc ? "$100.20" : "$100.39");
  expect(long).toHaveTextContent(btc ? "$100.05" : "$100.10");
  fireEvent.blur(plot);
  expect(reading).toHaveTextContent("$120.00");
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
});

it.each(["spy", "btc"] as const)("keeps narrow %s candles inside a single day", async id => {
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(300);
  const btc = id === "btc";
  const plot = await openMonth(id);
  expect(plot).toHaveAccessibleName(btc ? /8h candlesticks/ : /2h candlesticks/);
  expect(plot.querySelectorAll("rect")).toHaveLength(btc ? 32 * 3 : 22 * 4);
  fireEvent.keyDown(plot, {key: "End"});
  expect(screen.getByLabelText("Candle prices")).toHaveTextContent(btc
    ? "O100.00H120.00L99.00C120.00" : "O110.00H120.00L109.00C120.00");
  const reading = document.querySelector(".market-reading");
  for (let i = 1; i < (btc ? 3 : 4); i++) fireEvent.keyDown(plot, {key: "ArrowLeft"});
  expect(reading).toHaveTextContent(btc ? "00:00 UTC" : "09:30 ET");
  expect(document.querySelector(".market-cursor time")).toHaveAttribute("datetime", last);
  fireEvent.keyDown(plot, {key: "ArrowLeft"});
  expect(reading).toHaveTextContent(btc ? "16:00 UTC" : "15:30 ET");
  expect(document.querySelector(".market-cursor time")).toHaveAttribute("datetime", "2026-03-30");
});

it.each(["gap", "offline"] as const)("retains the full daily range on a 1M feed failure (%s)", async feed => {
  const plot = await openMonth("qqq", feed);
  expect(plot).toHaveAccessibleName(/Daily candlesticks/);
  expect(plot.querySelectorAll("rect")).toHaveLength(22);
  expect(screen.getByText("$120.00")).toBeVisible();
  fireEvent.keyDown(plot, {key: "Home"});
  expect(document.querySelector(".market-cursor time")).toHaveAttribute("datetime", "2026-03-02");
});
