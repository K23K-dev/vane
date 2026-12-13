import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Indicator } from "../../lib/market";
import { TabCacheProvider } from "../../lib/tabCache";
import CryptoOverview from "./CryptoOverview";
import MarketHistory from "../../charts/MarketHistory";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
});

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
const cryptoTab = <TabCacheProvider>
  <CryptoOverview revision={0} onRefresh={() => {}}/>
</TabCacheProvider>;
const reply = (body: unknown) => Promise.resolve({ok: true, json: async () => body});

it("opens Bitcoin by default and reuses it for both drawdowns and intraday updates", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(utc(399) + "T03:00:00Z"));
  let price = 90;
  const request = vi.fn((url: string) => {
    if (url === "/api/crypto/btc/history") return reply(btc);
    if (url === "/api/crypto/btc") {
      const tail = [...history.slice(-28, -1), { ...history.at(-1)!, value: price }];
      return reply({ series: { ...btc, value: price, history: tail }, high_52w: 120, high_all: 150 });
    }
    return Promise.reject(new Error("Sentiment unavailable"));
  });
  vi.stubGlobal("fetch", request);
  render(cryptoTab);
  const priceButton = await screen.findByRole("button", {name: /Bitcoin · BTC\/USD.*90\.00/});
  expect(priceButton).toHaveTextContent("24h -10.00%");
  expect(screen.getByRole("button", {name: /Crypto Fear/})).toBeDisabled();
  expect(priceButton).toHaveAttribute("aria-pressed", "true");
  const chart = within(await screen.findByRole("region", {name: "Bitcoin · BTC/USD history"}));
  expect(chart.getByRole("button", {name: "Candlestick chart", pressed: true})).toBeVisible();
  expect(chart.getByText(/In progress/)).toBeVisible();
  expect(chart.getByText(/-10.00% 24h/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: /BTC vs 52W high/}));
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("52-week high$120.00");
  fireEvent.click(screen.getByRole("button", {name: /BTC vs all-time high/}));
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("All-time high$150.00");
  expect(screen.getByRole("region", {name: /BTC drawdown · All time/})).toHaveTextContent("-40.00%");
  price = 105;
  vi.setSystemTime(Date.now() + 300_000);
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("Latest price$105.00");
  expect(request.mock.calls.filter(([url]) => url.endsWith("/history"))).toHaveLength(1);
});

it("shows an attributed, dated zero sentiment score when Bitcoin is offline", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date(utc(400) + "T00:30:00Z"));
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url === "/api/crypto/crypto_fear_greed") return reply({series: fear});
    if (url === "/api/crypto/crypto_fear_greed/history") return reply(fear);
    return Promise.reject(new Error("Price unavailable"));
  }));
  render(cryptoTab);
  const button = await screen.findByRole("button", {name: /Crypto Fear.*Extreme fear/});
  expect(button).toHaveTextContent("Alternative.me0Extreme fearAs of");
  expect(screen.getByRole("button", {name: /Bitcoin · BTC/})).toBeDisabled();
  fireEvent.click(button);
  const chart = within(await screen.findByRole("region", {name: "Crypto Fear & Greed history"}));
  expect(chart.queryByLabelText("Bitcoin chart overlays")).toBeNull();
  expect(chart.getByRole("link", {name: "Alternative.me"})).toHaveAttribute("href", fear.source_url);
  expect(chart.getByLabelText("Earlier sentiment")).toHaveTextContent("1 day ago10 Extreme fear");
  expect(chart.getByLabelText("Earlier sentiment")).toHaveTextContent("30 days ago10 Extreme fear");
});

it("keeps daily averages aligned to candle closes and restores the normal range after a cycle view", () => {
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
  expect(container.querySelectorAll("path.btc-sma")).toHaveLength(2);
  fireEvent.keyDown(screen.getByRole("img"), {key: "ArrowLeft"});
  expect(long()).toHaveTextContent("$1,899.50");
  fireEvent.click(cycle());
  expect(button("All")).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText(/Year 1 · 1 day since Apr 20, 2024/)).toBeVisible();
  expect(container.querySelectorAll("[data-halving]")).toHaveLength(2);
  expect(long()).toHaveTextContent("$1,900.50");
  fireEvent.click(button("Log scale"));
  expect(button("Log scale")).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(button("Area chart"));
  expect(container.querySelectorAll("path.btc-sma")).toHaveLength(2);
  fireEvent.click(short());
  expect(container.querySelectorAll("path.btc-sma")).toHaveLength(1);
  fireEvent.click(cycle());
  expect(button("1M")).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector("[data-halving]")).toBeNull();
  unmount();
  render(<MarketHistory indicator={series}/>);
  expect(short()).toHaveAttribute("aria-pressed", "false");
  expect(long()).toHaveAttribute("aria-pressed", "true");
});
