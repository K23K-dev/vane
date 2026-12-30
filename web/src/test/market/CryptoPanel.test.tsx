import { useState } from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { Indicator, MarketSnapshot } from "../../lib/market";
import { TabCacheProvider } from "../../lib/tabCache";
import MarketOverview from "../../features/market/MarketOverview";
import MarketHistory from "../../charts/MarketHistory";

const utc = (day: number) => new Date(Date.UTC(2014, 8, 17 + day)).toISOString().slice(0, 10);
const history = Array.from({length: 400}, (_, index) => ({
  date: utc(index), open: 90, high: index ? 120 : 150, low: 80, value: 90,
}));
const btc: Indicator = {
  id: "btc", label: "Bitcoin · BTC/USD", unit: "usd", value: 90, as_of: utc(399),
  change: -10, change_pct: -10, source: "Kraken", source_url: "https://www.kraken.com/prices/bitcoin",
  note: null, history,
};
const fear: Indicator = {
  id: "crypto_fear_greed", label: "Crypto Fear & Greed", unit: "index", value: 0, rating: "extreme fear",
  as_of: utc(399), change: -10, change_pct: null, source: "Alternative.me",
  source_url: "https://alternative.me/crypto/fear-and-greed-index/", note: null,
  history: [369, 392, 398, 399].map(i => ({date: utc(i), value: i === 399 ? 0 : 10, rating: "extreme fear"})),
};
function BitcoinOverview({revision}: {revision: number}) {
  const [focus, setFocus] = useState("btc");
  return <MarketOverview data={null} loading={false} error="" onRefresh={() => {}}
    focus={focus} onFocusChange={setFocus} revision={revision}/>;
}
const cryptoPanel = (revision = 0) => <BitcoinOverview revision={revision}/>;
const reply = (body: unknown) => Promise.resolve({ok: true, json: async () => body});

it("switches between Bitcoin and a stock in the shared chart without hiding the other quotes", async () => {
  const data: MarketSnapshot = {
    as_of: "2026-12-11", warnings: [], sectors: [],
    indicators: [{
      id: "qqq", label: "Nasdaq-100", unit: "usd", value: 101, as_of: "2026-12-11",
      change: 1, change_pct: 1, source: "Test", source_url: "https://example.com", note: null,
      history: [{date: "2026-12-10", value: 100}, {date: "2026-12-11", value: 101}],
    }],
  };
  const request = vi.fn((url: string) => {
    if (url === "/api/crypto/btc") return reply({series: {...btc, history: history.slice(-28)}, high_all: null});
    if (url === "/api/crypto/btc/history") return reply(btc);
    if (url === "/api/crypto/crypto_fear_greed") return reply({series: fear});
    throw new Error("Unexpected request " + url);
  });
  vi.stubGlobal("fetch", request);
  render(<MarketOverview data={data} loading={false} error="" onRefresh={() => {}}/>, {wrapper: TabCacheProvider});
  const qqq = {name: "View Nasdaq-100 history"};
  fireEvent.click(screen.getByRole("button", qqq));
  expect(screen.getByRole("region", {name: "Nasdaq-100 history"})).toBeVisible();
  const bitcoin = await screen.findByRole("button", {name: /Bitcoin · BTC.*90\.00/});
  expect(request.mock.calls.map(([url]) => url).sort()).toEqual(["/api/crypto/btc", "/api/crypto/crypto_fear_greed"]);
  fireEvent.click(bitcoin);
  const chart = await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"});
  expect(bitcoin).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", {name: /BTC drawdown/})).toBeDisabled();
  expect(screen.getByRole("button", qqq)).toBeVisible();
  expect(screen.queryByRole("region", {name: "Nasdaq-100 history"})).toBeNull();
  fireEvent.click(screen.getByRole("button", qqq));
  expect(bitcoin).toHaveAttribute("aria-pressed", "false");
  expect(chart).not.toBeInTheDocument();
  expect(screen.getByRole("button", {...qqq, pressed: true})).toBeVisible();
  expect(screen.getByRole("region", {name: "Nasdaq-100 history"})).toBeVisible();
});

it("uses the same Bitcoin all-time high for the preview, chart and intraday updates", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(utc(399) + "T03:00:00Z"));
  let price = 90;
  const request = vi.fn((url: string) => {
    if (url === "/api/crypto/btc/history") return reply(btc);
    if (url === "/api/crypto/btc") {
      const tail = [...history.slice(-28, -1), { ...history.at(-1)!, value: price }];
      const drawdowns = [-35, ...Array(89).fill(-40), (price - 150) / 150 * 100];
      return reply({ series: { ...btc, value: price, history: tail }, high_all: 150, high_date: utc(0), drawdowns });
    }
    return Promise.reject(new Error("Sentiment unavailable"));
  });
  vi.stubGlobal("fetch", request);
  render(cryptoPanel(), {wrapper: TabCacheProvider});
  const priceButton = await screen.findByRole("button", {name: /Bitcoin · BTC\/USD.*90\.00/});
  expect(priceButton).toHaveTextContent("24h -10.00%");
  expect(screen.getByRole("button", {name: /Crypto Fear/})).toBeDisabled();
  expect(priceButton).toHaveAttribute("aria-pressed", "true");
  const chart = within(await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"}));
  expect(chart.getByRole("img", {name: /candlesticks/})).toBeVisible();
  expect(chart.queryByRole("group", {name: "Chart type"})).toBeNull();
  expect(chart.queryByText(/In progress/)).toBeNull();
  expect(chart.getByText(/-10.00% 24h/)).toBeVisible();
  const drawdown = within(screen.getByRole("region", {name: "Crypto"})).getByRole("button", {name: /BTC drawdown/});
  expect(drawdown).toHaveTextContent("-40.00%");
  expect(drawdown).toHaveTextContent("Sep 17, 2014");
  expect(drawdown).not.toHaveTextContent("Intraday");
  expect(drawdown).toHaveTextContent("High $150.00");
  expect(drawdown.querySelector('svg[aria-hidden="true"]')).toBeVisible();
  fireEvent.click(drawdown);
  const drawdownChart = screen.getByRole("region", {name: "BTC drawdown history"});
  expect(within(drawdownChart).queryByRole("link", {name: /Kraken/})).toBeNull();
  fireEvent.click(within(drawdownChart).getByRole("button", {name: "1Y"}));
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("All-time high$150.00High dateSep 17, 2014");
  expect(drawdownChart).toHaveTextContent("-40.00%");
  price = 105;
  vi.setSystemTime(Date.now() + 300_000);
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("Latest price$105.00");
  expect(drawdown).toHaveTextContent("-30.00%");
  expect(drawdownChart).toHaveTextContent("-30.00%");
  expect(request.mock.calls.filter(([url]) => url.endsWith("/history"))).toHaveLength(1);
});

it.each([
  ["yesterday's fallback", {...btc, as_of: utc(398), value: null, history: history.slice(0, -1)}],
  ["an incomplete last day", {...btc, history: history.slice(0, -1)}],
  ["a different source", {...btc, source: "Yahoo Finance"}],
] as const)("does not cache %s as the current Bitcoin history", async (_, mismatch) => {
  const load = vi.fn().mockResolvedValueOnce(await reply(mismatch)).mockResolvedValue(await reply(btc));
  const tail = [...history.slice(-28, -1), {...history.at(-1)!, value: 105}];
  vi.stubGlobal("fetch", (url: string) => {
    if (url.endsWith("/history")) return load();
    if (url.endsWith("/btc")) return reply({series: {...btc, value: 105, history: tail}});
    return reply({series: fear});
  });
  render(cryptoPanel(), {wrapper: TabCacheProvider});
  expect(await screen.findByText("History unavailable.")).toBeVisible();
  expect(screen.getByRole("button", {name: /Bitcoin · BTC/})).toHaveTextContent("$105.00");
  fireEvent.click(screen.getByRole("button", {name:"Retry"}));
  const chart = await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"});
  expect(chart).toHaveTextContent("$105.00");
  expect(load).toHaveBeenCalledTimes(2);
});

it("dates the last completed Bitcoin close when spot is unavailable, keeping historical candles interactive", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(utc(399) + "T03:00:00Z"));
  const note = "Bitcoin quote unavailable. Only completed daily prices are shown.";
  const completed = history.slice(0, -1).map(point => ({...point, open: 80}));
  const fallback = {...btc, as_of: utc(398), history: completed, value: null, change: null, change_pct: null, note};
  let live = false;
  vi.stubGlobal("fetch", (url: string) => {
    const series = live ? btc : fallback;
    if (url.endsWith("/history")) return reply(series);
    if (url.endsWith("/btc")) return reply({series: {...series, history: series.history.slice(-28)}});
    return reply({series: fear});
  });
  const view = render(cryptoPanel(), {wrapper: TabCacheProvider});
  const chart = await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"});
  expect(screen.getByText(note)).toBeVisible();
  expect(screen.getByRole("button", {name: /Bitcoin · BTC/})).toHaveTextContent("—");
  const reading = chart.querySelector(".market-reading")!;
  expect(reading).toHaveTextContent("$90.00");
  expect(reading).not.toHaveTextContent("%");
  expect(reading.querySelector("time")).toHaveAttribute("datetime", utc(398));
  expect(reading).toHaveTextContent(/Close.*UTC/);
  const plot = within(chart).getByRole("img");
  fireEvent.keyDown(plot, {key: "ArrowLeft"});
  expect(chart.querySelector(".market-cursor time")).toHaveAttribute("datetime", utc(397));
  expect(reading).toHaveTextContent("+12.50%");
  fireEvent.blur(plot);
  live = true;
  view.rerender(cryptoPanel(1));
  expect(await within(chart).findByText(/-10.00% 24h/)).toBeVisible();
  expect(screen.queryByText(note)).toBeNull();
  expect(reading.querySelector("time")).toBeNull();
});

it("retries a gapped Bitcoin archive for drawdown without losing the usable price chart", async () => {
  const gapped = {...btc, history: history.filter((_, i) => i !== 10)};
  let repaired = false;
  const load = vi.fn(() => reply(repaired ? btc : gapped));
  vi.stubGlobal("fetch", (url: string) => {
    if (url.endsWith("/history")) return load();
    if (url.endsWith("/btc")) return reply({series: {...btc, history: history.slice(-28)}, high_all: 150});
    return reply({series: fear});
  });
  render(cryptoPanel(), {wrapper: TabCacheProvider});
  expect(await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"})).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: /BTC drawdown/}));
  expect(await screen.findByText("History unavailable.")).toBeVisible();
  expect(load).toHaveBeenCalledTimes(2);
  repaired = true;
  fireEvent.click(screen.getByRole("button", {name:"Retry"}));
  expect(await screen.findByRole("region", {name: "BTC drawdown history"})).toHaveTextContent("-40.00%");
  expect(load).toHaveBeenCalledTimes(3);
  fireEvent.click(screen.getByRole("button", {name: /Bitcoin · BTC/}));
  fireEvent.click(screen.getByRole("button", {name: /BTC drawdown/}));
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("All-time high$150.00");
  expect(load).toHaveBeenCalledTimes(3);
});

it("retains Bitcoin after an unsuccessful refresh, then clears the warning on recovery", async () => {
  let offline = false;
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url.endsWith("/history")) return reply(btc);
    if (url.endsWith("/btc")) return reply({series: offline ? {...btc, history:[]} : btc});
    return reply({series:fear});
  }));
  const view = render(cryptoPanel(), {wrapper: TabCacheProvider});
  const chart = await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"});
  offline = true;
  view.rerender(cryptoPanel(1));
  expect(await screen.findByText(/Showing previous Bitcoin data/)).toBeVisible();
  expect(chart).toBeVisible();
  offline = false;
  await act(async () => view.rerender(cryptoPanel(2)));
  expect(screen.queryByText(/Showing previous Bitcoin data/)).toBeNull();
});

it("shows daily sentiment change until the reading goes stale and credits the source on the chart", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(utc(399) + "T23:30:00Z"));
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url === "/api/crypto/crypto_fear_greed") return reply({series: fear});
    if (url === "/api/crypto/crypto_fear_greed/history") return reply(fear);
    return Promise.reject(new Error("Price unavailable"));
  }));
  const view = render(cryptoPanel(), {wrapper: TabCacheProvider});
  const button = await screen.findByRole("button", {name: /Crypto Fear.*Extreme fear/});
  expect(button).toHaveTextContent(/0\s*Extreme fear/);
  expect(button).toHaveTextContent("-10.00 pts");
  expect(button).not.toHaveTextContent(fear.source);
  expect(button).toHaveAttribute("title", fear.source);
  vi.setSystemTime(new Date(utc(400) + "T00:30:00Z"));
  view.rerender(cryptoPanel());
  expect(button).toHaveTextContent("As of");
  expect(screen.getByRole("button", {name: /Bitcoin · BTC/})).toBeDisabled();
  fireEvent.click(button);
  const chart = within(await screen.findByRole("region", {name: "Crypto Fear & Greed history"}));
  expect(chart.queryByLabelText("Bitcoin chart overlays")).toBeNull();
  expect(chart.getByRole("link", {name: "Alternative.me"})).toHaveAttribute("href", fear.source_url);
  expect(chart.getByLabelText("Earlier sentiment")).toHaveTextContent("1 day ago10 Extreme fear");
  expect(chart.getByLabelText("Earlier sentiment")).toHaveTextContent("30 days ago10 Extreme fear");
});

it("keeps daily averages aligned to candle closes and restores the normal range after a cycle view", () => {
  localStorage.setItem("disclosed.market-chart.v1", "area");
  const history = Array.from({length: 2000}, (_, i) => ({
    date: new Date(Date.UTC(2024, 3, 21) - (1999 - i) * 86_400_000).toISOString().slice(0, 10),
    open: i + 1, high: i + 2, low: i + 1, value: i + 1,
  }));
  const series = {...btc, value: 2000, history, as_of: "2024-04-21"};
  const {container, unmount} = render(<MarketHistory indicator={series}/>);
  const button = (name: string) => screen.getByRole("button", {name});
  const short = () => button("50-day simple moving average");
  const long = () => button("200-day simple moving average");
  const cycle = () => button("4-year halving cycle");
  fireEvent.click(button("1M"));
  expect(short()).toHaveTextContent("$1,975.50");
  expect(long()).toHaveTextContent("$1,900.50");
  expect(container.querySelectorAll("path[data-average]")).toHaveLength(2);
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
  expect(screen.getByRole("img", {name: /Daily candlesticks/})).toBeVisible();
  expect(screen.queryByText("Daily")).toBeNull();
  fireEvent.keyDown(screen.getByRole("img"), {key: "ArrowLeft"});
  expect(screen.getByLabelText("Candle prices")).toHaveTextContent("C1999.00");
  expect(long()).toHaveTextContent("$1,899.50");
  expect(container.querySelector(".market-reading")).not.toHaveTextContent(/Apr 20|UTC/);
  expect(container.querySelector(".market-cursor time")).toHaveAttribute("datetime", "2024-04-20");
  fireEvent.click(cycle());
  expect(button("All")).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
  expect(screen.getByRole("img", {name: /2 weeks candlesticks/})).toBeVisible();
  expect(screen.queryByText("2 weeks")).toBeNull();
  expect(screen.queryByText(/Year \d+ · \d+ days? since/)).toBeNull();
  expect(container.querySelectorAll("[data-halving]")).toHaveLength(2);
  expect(screen.queryByRole("link", {name: /Halving dates|Kraken/})).toBeNull();
  expect(screen.getByRole("link", {name: /TradingView/})).toBeVisible();
  expect(long()).toHaveTextContent("$1,900.50");
  fireEvent.click(button("Log scale"));
  expect(button("Log scale")).toHaveAttribute("aria-pressed", "false");
  expect(screen.queryByRole("button", {name: "Area chart"})).toBeNull();
  expect(screen.getByRole("img", {name: /candlesticks/})).toBeVisible();
  expect(localStorage.getItem("disclosed.market-chart.v1")).toBe("area");
  expect(container.querySelectorAll("path[data-average]")).toHaveLength(2);
  fireEvent.click(short());
  expect(JSON.parse(localStorage.getItem("vane.bitcoin-overlays.v1")!)).toMatchObject({50: false, 200: true});
  expect(container.querySelectorAll("path[data-average]")).toHaveLength(1);
  fireEvent.click(cycle());
  expect(button("1M")).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector("[data-halving]")).toBeNull();
  unmount();
  render(<MarketHistory indicator={series}/>);
  expect(short()).toHaveAttribute("aria-pressed", "false");
  expect(long()).toHaveAttribute("aria-pressed", "true");
});
