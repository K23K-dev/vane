import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { IDBFactory } from "fake-indexeddb";
import { expect, it, vi } from "vitest";
import type { Indicator, MarketSnapshot, Observation } from "../../lib/market";
import { readHistory, rememberHistory } from "../../lib/historyStore";
import { TabCacheProvider } from "../../lib/tabCache";
import MarketHistory, { historicalRanks } from "../../charts/MarketHistory";
import { revealChart } from "../../charts/interaction";
import MarketOverview from "../../features/market/MarketOverview";
import { intradaySeries, withSession } from "../../features/market/useIntraday";
import { useMarket } from "../../features/market/useMarket";

function expectCursorDate(date: string) {
  expect(screen.getByText(date, {selector: ".market-reading span"})).toBeVisible();
  expect(screen.getByText(date, {selector: ".market-cursor time"})).toBeVisible();
}

// Stock tests assert exact history requests. Crypto feeds have separate integration tests.
vi.mock("../../features/market/useCrypto", () => ({
  useCrypto: () => ({preview: undefined, loading: false, failed: false}),
}));

const marketProps = { loading: false, error: "", onRefresh: () => {} };
const indicators = [
  ["spy", "S&P 500", "AMEX:SPY"], ["qqq", "Nasdaq-100", "NASDAQ:QQQ"],
  ["vix", "S&P 500 volatility", "CBOE:VIX"], ["vxn", "Nasdaq volatility", "CBOE:VXN"],
  ["cape", "Shiller P/E", "MULTPL:SHILLER_PE_RATIO_MONTH"],
];
const sectorTickers = ["XLC", "XLY", "XLP", "XLE", "XLF", "XLV", "XLI", "XLB", "XLRE", "XLK", "XLU"];

it("never labels a multi-day move as today's return if the daily snapshot missed a close", () => {
  const bar = {date: "2026-12-16T14:30:00Z", open: 105, low: 104, high: 110, value: 108};
  const feed = {configured: true, session: "2026-12-16", previous_session: "2026-12-15",
    sectors: {}, sector_as_of: null, bars: {spy: [bar], qqq: []}, warning: null};
  const stale = series([{date: "2026-12-14", value: 100}]);
  const session = intradaySeries(feed, stale);
  expect(session?.candle?.value).toBe(108);
  expect(session?.previous).toBeUndefined();
  const legacy = {...feed, previous_session: null};
  expect(intradaySeries(legacy, stale)?.previous).toBeUndefined();
  expect(intradaySeries({...legacy, previous_closes: {spy: 102}}, stale)?.previous).toBe(102);
  const friday = series([{date: "2026-12-11", value: 96}]);
  expect(intradaySeries({...legacy, session: "2026-12-14",
    bars: {spy: [{...bar, date: "2026-12-14T14:30:00Z"}]}}, friday)?.previous).toBe(96);
});

it("keeps only the daily price if opening or intervening intervals are missing", () => {
  const daily = series([{date: "2025-09-12", value: 95}]);
  const final = {date: "2025-09-15T19:55:00Z", open: 100, high: 101, low: 99, value: 100};
  const first = {...final, date: "2025-09-15T13:30:00Z", open: 90, low: 88};
  for (const bars of [[final], [first, final]]) {
    const session = intradaySeries({session: "2025-09-15", configured: true, bars: {spy: bars},
      sectors: {}, sector_as_of: null, warning: null}, daily)!;
    expect(withSession(daily, session).history.at(-1)).toEqual({date: "2025-09-15", value: 100});
    expect(session.bars).toHaveLength(bars.length);
  }
  const continuous = intradaySeries({session: "2025-09-15", configured: true,
    bars: {spy: [first, {...final, date: "2025-09-15T13:35:00Z"}]}, sectors: {}, sector_as_of: null, warning: null}, daily)!;
  expect(continuous.candle).toEqual({date: "2025-09-15", open: 90, high: 101, low: 88, value: 100});
});

it("uses the same previous close for settled ETF rows and 1D charts when daily history skips a session", async () => {
  const day = "2026-12-23";
  const spy = {...series([{date: "2026-12-21", value: 731.48}, {date: day, value: 734.44}]),
    change: 2.96, change_pct: 0.40};
  const qqq = {...series([{date: "2026-12-21", value: 677.99}, {date: day, value: 677.26}], "qqq"),
    unit: "usd" as const, change: -0.73, change_pct: -0.11};
  const data = {...marketData(spy, qqq), as_of: "2026-12-24T04:04:42Z", expected_session: day,
    partial_history: ["spy", "qqq"], intraday_enabled: true};
  const date = "2026-12-23T20:55:00Z";
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, source: "Yahoo Finance", session: day, previous_session: "2026-12-22",
    previous_closes: {spy: 728.70, qqq: 669.19},
    bars: {
      spy: [{date, open: 734.32, high: 734.82, low: 734.08, value: 734.44}],
      qqq: [{date, open: 677, high: 678, low: 676, value: 677.26}],
    },
  })));
  const {container} = render(<MarketOverview {...marketProps} data={data}/>);
  await screen.findByText("16:00 ET", {exact: false, selector: ".market-reading-date"});
  for (const [name, expected] of [["S&P 500", "+0.79%"], ["Nasdaq-100", "+1.21%"]]) {
    const row = screen.getByRole("button", {name: "View " + name + " history"});
    fireEvent.click(row);
    expect(container.querySelector(".market-reading")).toHaveTextContent(expected);
    expect(row).toHaveTextContent(expected);
    expect(row).toHaveAttribute("data-trend", "up");
  }
});

it("updates the 1D price, return and final candle when SPY and QQQ settle after the intraday feed", async () => {
  const previous = "2026-12-28", day = "2026-12-29";
  const prior = {date: previous, value: 738.58};
  const spy = {...series([prior]), source: "Yahoo Finance"};
  const qqq = {...series([{...prior, value: 678.67}], "qqq"), unit: "usd" as const};
  const data = {...marketData(spy, qqq), as_of: day + "T20:59:00Z", intraday_enabled: true, partial_history: ["spy", "qqq"]};
  const last = {date: day + "T20:55:00Z", open: 736.02, high: 736.49, low: 735.93, value: 736.22};
  const fetchFeed = vi.fn(async () => Response.json({
    configured: true, source: "Tiingo", session: day, previous_session: previous, equity_close: day + "T21:00:00Z",
    bars: {
      spy: [{date: day + "T20:50:00Z", open: 736.25, high: 736.37, low: 735.885, value: 735.895}, last],
      qqq: [{...last, open: 674.10, high: 675.02, low: 674.06, value: 674.69}],
    },
  }));
  vi.stubGlobal("fetch", fetchFeed);
  const {rerender} = render(<MarketOverview {...marketProps} data={data}/>);
  const chart = () => within(screen.getByRole("region", {name: /history$/}));
  const spyRow = screen.getByRole("button", {name: "View S&P 500 history"});
  await within(spyRow).findByText("$736.22");
  expect(chart().getByText("$736.22")).toBeVisible();
  expect(chart().getByText("-0.32%")).toBeVisible();
  const settle = (item: Indicator, value: number) => ({...item, as_of: day, value,
    history: [...item.history, {date: day, value}]});
  rerender(<MarketOverview {...marketProps} data={{...data, as_of: day + "T21:30:00Z",
    indicators: [settle(spy, 736.27), settle(qqq, 674.72)]}}/>);
  expect(spyRow).toHaveTextContent("$736.27-0.31%");
  expect(chart().getByText("$736.27")).toBeVisible();
  expect(chart().getByText("-0.31%")).toBeVisible();
  expect(chart().queryByLabelText("Candle prices")).toBeNull();
  expect(chart().getByRole("link", {name: "Tiingo"})).toBeVisible();
  expect(chart().getByRole("link", {name: "Yahoo Finance"})).toBeVisible();
  const plot = chart().getByRole("img");
  fireEvent.keyDown(plot, {key: "Home"});
  expect(chart().getByText("$735.90")).toBeVisible();
  expect(chart().getByLabelText("Candle prices")).toHaveTextContent("L735.89C735.90");
  fireEvent.keyDown(plot, {key: "End"});
  expect(chart().getByText("$736.27")).toBeVisible();
  expect(chart().getByLabelText("Candle prices")).toHaveTextContent("C736.27");
  const qqqRow = screen.getByRole("button", {name: "View Nasdaq-100 history"});
  fireEvent.click(qqqRow);
  expect(qqqRow).toHaveTextContent("$674.72-0.58%");
  expect(chart().getByText("$674.72")).toBeVisible();
  expect(chart().getByText("-0.58%")).toBeVisible();
  expect(fetchFeed).toHaveBeenCalledTimes(1);
});

it("settles only the closing interval on short sessions and preserves gaps on regular days", () => {
  const day = "2026-12-24";
  const last = {date: day + "T17:55:00Z", open: 100, low: 99, high: 102, value: 101};
  const feed = {configured: true, session: day, equity_close: day + "T18:00:00Z",
    sectors: {}, sector_as_of: null, warning: null, bars: {spy: [last]}};
  const prices = intradaySeries(feed, series([{date: day, value: 103}]))!;
  expect(prices.bars).toEqual([{...last, date: day + "T18:00:00.000Z", high: 103, value: 103}]);
  expect(last.value).toBe(101);
  const regular = "2026-12-29";
  const early = {...last, date: regular + "T17:55:00Z"};
  const incomplete = {...feed, session: regular, equity_close: regular + "T21:00:00Z", bars: {spy: [early]}};
  const settled = intradaySeries(incomplete, series([{date: regular, value: 98}]))!;
  expect(settled.bars).toEqual([
    {...early, date: regular + "T18:00:00.000Z"},
    {date: regular + "T21:00:00.000Z", open: 98, low: 98, high: 98, value: 98, closing_print: true},
  ]);
  expect(intradaySeries(incomplete, series([{date: day, value: 98}]))!.bars).toHaveLength(1);
});

it("keeps the official price and uses only the prior session for a settled change", () => {
  const day = "2026-12-23";
  const daily = series([{date: "2026-12-22", value: 100}, {date: day, value: 105}]);
  const feed = {configured: true, session: day, previous_session: "2026-12-22", previous_closes: {spy: 98},
    sectors: {}, sector_as_of: null, warning: null,
    bars: {spy: [{date: "2026-12-23T20:55:00Z", open: 104, low: 103, high: 105, value: 104}]}};
  const session = intradaySeries(feed, daily)!;
  expect(session.bars.at(-1)?.value).toBe(105);
  const settled = withSession(daily, session);
  expect(settled.value).toBe(105);
  expect(settled.history).toBe(daily.history);
  expect(settled.change).toBe(5);
  expect(settled.change_pct).toBeCloseTo(5);
  expect(daily.change).toBe(1);
  const gap = series([{date: "2026-12-21", value: 100}, {date: day, value: 105}]);
  const missing = intradaySeries({...feed, previous_closes: {}}, gap)!;
  expect(withSession(gap, missing)).toMatchObject({value: 105, change: null, change_pct: null});
});

it("uses the actual timestamp of a separately published index closing print", () => {
  const bar = {date: "2026-12-16T21:00:00Z", open: 20, low: 20, high: 22, value: 21};
  const close = {...bar, closing_print: true, date: "2026-12-16T21:15:00Z", value: 22};
  const feed = {configured: true, session: "2026-12-16", bars: {vxn: [bar, close]},
    sectors: {}, sector_as_of: null, warning: null};
  const vxn = intradaySeries(feed, series([{date: "2026-12-15", value: 19}], "vxn"));
  expect(vxn?.bars.map(row => row.date)).toEqual(["2026-12-16T21:05:00.000Z", "2026-12-16T21:15:00.000Z"]);
  expect(vxn?.candle?.value).toBe(22);
});

it("keeps the detached VXN close in the quote and ends the 1D chart at the last real candle", async () => {
  const day = "2026-12-16";
  const daily = series([{date: "2026-12-14", value: 20}, {date: "2026-12-15", value: 21.02}], "vxn");
  const bars = [
    {date: day + "T20:50:00Z", open: 21.3, low: 21.2, high: 21.4, value: 21.4},
    {date: day + "T20:55:00Z", open: 21.4, low: 21.3, high: 21.65, value: 21.63},
    {date: day + "T21:15:00Z", open: 21.71, low: 21.71, high: 21.71, value: 21.71, closing_print: true},
  ];
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, source: "Yahoo Finance", session: day, previous_session: daily.as_of, bars: {vxn: bars},
  })));
  const data = {...marketData(daily), intraday_enabled: true};
  render(<MarketOverview {...marketProps} data={data}/>);
  const row = screen.getByRole("button", {name: "View Nasdaq volatility history"});
  await within(row).findByText("21.71");
  expect(row).toHaveTextContent("Nasdaq volatility");
  expect(row).not.toHaveTextContent("16:15");
  fireEvent.click(row);
  const panel = screen.getByRole("region", {name: "Nasdaq volatility history"});
  const chart = within(panel);
  expect(panel).not.toHaveTextContent(/16:15|Official close/);
  expect(chart.getByText("21.71")).toBeVisible();
  expect(chart.getByText("+0.69 pts")).toBeVisible();
  expect(chart.getByText("16:00")).toBeVisible();
  expect(chart.queryByLabelText("Candle prices")).toBeNull();
  expect(chart.getByText("5 min")).toBeVisible();
  expect(panel.querySelectorAll(".market-candles rect")).toHaveLength(2);
  expect(panel.querySelector(".market-candles > line")).toBeNull();
  const plot = chart.getByRole("img");
  fireEvent.keyDown(plot, {key: "End"});
  expect(chart.getByText("Dec 16, 2026 · 16:00 ET · Delayed")).toBeVisible();
  expect(chart.getByLabelText("Candle prices")).toHaveTextContent("C21.63");
  expect(chart.getByText("+0.61 pts")).toBeVisible();
  fireEvent.blur(plot);
  expect(chart.queryByLabelText("Candle prices")).toBeNull();
  expect(chart.getByText("+0.69 pts")).toBeVisible();
  fireEvent.click(chart.getByText("All"));
  expect(panel).not.toHaveTextContent("16:15");
  expect(chart.getByText("21.71")).toBeVisible();
});

it("keeps a real VXN five-minute candle that ends at 16:15", () => {
  const day = "2026-12-16";
  const daily = series([{date: "2026-12-15", value: 20}], "vxn");
  const bar = {date: day + "T21:15:00Z", open: 20, low: 19, high: 21, value: 20.5};
  render(<MarketHistory indicator={daily} intraday={{day, source: "Yahoo Finance", bars: [bar]}}/>);
  expect(screen.getByText("Dec 16, 2026 · 16:15 ET · Delayed")).toBeVisible();
  expect(screen.getByText("5 min")).toBeVisible();
});

it("shows an ETF auction separately from missing candles and uses the previous daily VIX close", async () => {
  const day = "2026-12-24", previous = "2026-12-23";
  const spy = series([{date: previous, value: 734.44}, {date: day, value: 740.23}]);
  const vix = series([{date: previous, value: 15.68}, {date: day, value: 14.82}], "vix");
  const data = {...marketData(spy, vix), expected_session: day, intraday_enabled: true};
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, source: "Yahoo Finance", session: day, previous_session: previous,
    bars: {
      spy: [
        {date: day + "T17:45:00Z", open: 739, low: 738, high: 740, value: 739.30},
        {date: day + "T18:00:00Z", open: 740.23, low: 740.23, high: 740.23, value: 740.23, closing_print: true},
      ],
      vix: [{date: day + "T18:10:00Z", open: 14.89, low: 14.82, high: 14.92, value: 14.82}],
    },
  })));
  const {container} = render(<MarketOverview {...marketProps} data={data}/>);
  const chart = within(screen.getByRole("region", {name: "S&P 500 history"}));
  expect(await chart.findByText("Official close")).toBeVisible();
  expect(chart.getByText("$740.23")).toBeVisible();
  expect(chart.queryByLabelText("Candle prices")).toBeNull();
  expect(container.querySelectorAll(".market-candles rect")).toHaveLength(1);
  expect(chart.getByText(/13:00 ET/)).toBeVisible();
  expect(chart.getByText("+0.79%")).toBeVisible();
  fireEvent.keyDown(chart.getByRole("img"), {key: "ArrowLeft"});
  expect(chart.getByText("5 min")).toBeVisible();
  expect(chart.getByLabelText("Candle prices")).toHaveTextContent("C739.30");
  expect(chart.getByText("+0.66%")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "View S&P 500 volatility history"}));
  const index = within(screen.getByRole("region", {name: "S&P 500 volatility history"}));
  expect(index.getByText("1D")).toHaveAttribute("aria-pressed", "true");
  expect(index.getByText(/13:15 ET/)).toBeVisible();
  expect(index.getByText("-0.86 pts")).toBeVisible();
});

it("marks lagging closes and suspends stale dip signals when the session advances before the snapshot", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-16T20:59:00Z"));
  const daily = [{date: "2026-12-14", value: 100}, {date: "2026-12-15", value: 89}];
  const stocks = series(daily);
  const data = {...marketData(stocks, series(daily, "qqq"), {...stocks, id: "spx"},
    series([{date: "2026-12-15", value: 27}], "vix")), expected_session: "2026-12-15", intraday_enabled: true};
  const bar = {date: "2026-12-16T20:55:00Z", open: 90, low: 89, high: 92, value: 91};
  vi.stubGlobal("fetch", vi.fn(async (path: string) => path === "/api/market/summary" ? Response.json(data)
    : Response.json({configured: true, session: "2026-12-16", bars: data.expected_session === "2026-12-16" ? {spy: [bar]} : {}})));
  function Dashboard() {
    return <MarketOverview {...useMarket(true)}/>;
  }
  await act(async () => { render(<Dashboard/>); });
  const dip = screen.getByRole("region", {name: "SPX dip signals"});
  expect(dip).toHaveTextContent("Triggered");
  expect(screen.queryByText("As of Dec 15")).toBeNull();
  data.expected_session = "2026-12-16";
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(screen.getByRole("button", {name: "View S&P 500 history"})).toHaveTextContent("S&P 500$91.00");
  expect(screen.getByRole("button", {name: "View Nasdaq-100 history"})).toHaveTextContent("As of Dec 15");
  expect(screen.getByRole("button", {name: "View S&P 500 volatility history"})).toHaveTextContent("As of Dec 15");
  expect(dip).toHaveTextContent("Unavailable");
  expect(dip).not.toHaveTextContent("Triggered");
  data.as_of = "2026-12-16T21:10:00Z";
  data.indicators = data.indicators.map(item => ({...item, as_of: data.expected_session,
    history: [...item.history, {date: data.expected_session, value: item.value!}]}));
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(screen.queryByText("As of Dec 15")).toBeNull();
  expect(screen.getByRole("button", {name: "View S&P 500 history"})).toHaveTextContent("$89.00");
  expect(dip).toHaveTextContent("Triggered");
});

it("dates only overdue monthly indicators when a release deadline passes between snapshots", async () => {
  vi.useFakeTimers();
  const data = marketData(
    series([{date: "2026-11-01", value: 38.37}], "cape"),
    {...series([{date: "2026-10-31", value: 1.45e12}]), id: "margin_debt", label: "Margin debt"},
  );
  data.expected_session = "2026-12-11";
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(data)));
  function Dashboard() {
    return <MarketOverview {...useMarket(true)}/>;
  }
  await act(async () => { render(<Dashboard/>); });
  const cape = screen.getByRole("button", {name: "View Shiller P/E history"});
  const debt = screen.getByRole("button", {name: "View Margin debt history"});
  expect(cape).toHaveTextContent("Shiller P/E");
  data.stale_monthly = ["cape"];
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(cape).toHaveTextContent("As of Nov 2026");
  expect(debt).toHaveTextContent("FINRA · Monthly");
  data.stale_monthly = ["margin_debt"];
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(debt).toHaveAccessibleDescription("As of Oct 2026");
  expect(cape).toHaveTextContent("Shiller P/E");
});

it("shows delayed index bars and point changes without mixing today's VIX into daily dip signals", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-16T15:00:00Z"));
  const daily = [
    {date: "2026-12-14", open: 20, low: 19, high: 22, value: 21},
    {date: "2026-12-15", open: 21, low: 20, high: 28, value: 27},
  ];
  const spx = {...series([{date: "2026-12-14", value: 100}, {date: "2026-12-15", value: 89}]), id: "spx"};
  const data = {...marketData(spx, series(daily, "vix"), series(daily.slice(0, 1), "vxn")), intraday_enabled: true};
  const bars = [
    {date: "2026-12-16T14:30:00Z", open: 26, low: 23, high: 27, value: 24},
    {date: "2026-12-16T14:35:00Z", open: 24, low: 21, high: 24, value: 22},
  ];
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, source: "Tiingo", session: "2026-12-16", previous_session: "2026-12-15",
    previous_closes: {vix: 99, vxn: 23}, bars: {spy: [], qqq: [], vix: bars, vxn: bars.slice(0, 1)},
  })));
  const view = render(<MarketOverview {...marketProps} data={data}/>);
  const vix = screen.getByRole("button", {name: "View S&P 500 volatility history"});
  const vxn = screen.getByRole("button", {name: "View Nasdaq volatility history"});
  await within(vix).findByText("22.00");
  expect(vix).toHaveTextContent("S&P 500 volatility22.00-5.00 pts");
  expect(vxn).toHaveTextContent("Nasdaq volatility24.00+1.00 pts");
  expect(screen.getByRole("region", {name: "Market indicators"})).not.toHaveTextContent(/\d\d:\d\d ET/);
  expect(screen.getByRole("button", {name: /^10% dip \+/})).toHaveTextContent("Triggered");
  fireEvent.click(vix);
  const chart = within(screen.getByRole("region", {name: "S&P 500 volatility history"}));
  expect(chart.getByRole("link", {name: "Yahoo Finance"})).toBeVisible();
  expect(chart.queryByText("Tiingo")).toBeNull();
  expect(chart.getByText("Dec 16, 2026 · 09:40 ET · Delayed")).toBeVisible();
  expect(chart.getByText("-5.00 pts")).toBeVisible();
  expect(chart.getByText("Since 2026").parentElement).toHaveTextContent("50%");
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expect(chart.getByText("-3.00 pts")).toBeVisible();
  fireEvent.click(chart.getByText("All"));
  expect(chart.getByText("-5.00 pts 1D")).toBeVisible();
  expect(chart.getByText(/09:40 ET · Delayed/)).toBeVisible();
  fireEvent.keyDown(chart.getByRole("img"), {key: "ArrowLeft"});
  expect(chart.getByText("+6.00 pts")).toBeVisible();
  expect(chart.queryByText(/Delayed/)).toBeNull();
  fireEvent.click(vxn);
  expect(screen.getByRole("region", {name: "Nasdaq volatility history"})).toHaveTextContent("+1.00 pts");
  const final = series([...daily, {date: "2026-12-16", value: 25}], "vxn");
  view.rerender(<MarketOverview {...marketProps} data={{...data, indicators: [final]}}/>);
  expect(vxn).toHaveTextContent("Nasdaq volatility25.00");
  fireEvent.click(screen.getByText("All"));
  expect(screen.getByRole("region", {name: "Nasdaq volatility history"})).toHaveTextContent("25.00");
  expect(screen.queryByText(/Delayed/)).toBeNull();
  expect(daily).toHaveLength(2);
});

it("isolates missing and invalid volatility bars from the rest of the feed", async () => {
  const daily = [{date: "2026-12-14", value: 21}];
  const data = {...marketData(series(daily), series(daily, "vix"), series(daily, "vxn")), intraday_enabled: true};
  const bar = {date: "2026-12-16T14:30:00Z", low: 20, high: 23, open: 21, value: 22};
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, source: "Yahoo Finance", session: "2026-12-16", previous_session: "2026-12-15",
    bars: {spy: [bar], qqq: [], vix: [{...bar, high: 18}]},
  })));
  render(<MarketOverview {...marketProps} data={data}/>);
  await within(screen.getByRole("button", {name: "View S&P 500 history"})).findByText("$22.00");
  const date = /As of Dec 14/;
  expect(screen.getByRole("button", {name: "View S&P 500 volatility history"})).toHaveTextContent(date);
  expect(screen.getByRole("button", {name: "View Nasdaq volatility history"})).toHaveTextContent(date);
});

it("uses completed five-minute closes on ETF charts and 1D sectors until official closes arrive", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-16T14:45:00Z"));
  const daily = [{date: "2026-10-01", value: 90}, {date: "2026-12-14", value: 98}, {date: "2026-12-15", value: 100}];
  const data: MarketSnapshot = {
    as_of: "2026-12-15", warnings: [], intraday_enabled: true,
    indicators: ["spy", "qqq"].map(id => ({
      id, label: id.toUpperCase(), unit: "usd", as_of: "2026-12-15", value: 100,
      change: 2, change_pct: 2.04, history: daily, source: "Daily", source_url: "/daily", note: null,
    })),
    sectors: sectorTickers.map(ticker => ({ticker, name: ticker, as_of: "2026-12-15", day_pct: 1, month_pct: 2, ytd_pct: 3})),
  };
  const bars = [
    {date: "2026-12-16T14:30:00Z", open: 100, low: 99, high: 102, value: 101},
    {date: "2026-12-16T14:40:00Z", open: 101, low: 100, high: 107, value: 106},
  ];
  const payload = {configured: true, session: "2026-12-16", bars: {spy: bars, qqq: bars.slice(0, 1)},
    sectors: Object.fromEntries(sectorTickers.map(id => [id, 8])), sector_as_of: "2026-12-16T14:44:00Z"};
  const requests = vi.fn(async () => Response.json(payload));
  vi.stubGlobal("fetch", requests);
  const {container, rerender} = render(<MarketOverview {...marketProps} data={data}/>);
  const chart = within(screen.getByRole("region", {name: "SPY history"}));
  expect(await chart.findByText("1D")).toHaveAttribute("aria-pressed", "true");
  expect(chart.getByText("+6.00%")).toBeVisible();
  expect(chart.getByText("Dec 16, 2026 · 09:45 ET")).toBeVisible();
  expect(chart.getByRole("link", {name: "Tiingo"})).toBeVisible();
  expect(container.querySelectorAll(".market-candles rect")).toHaveLength(2);
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expect(chart.getByText("09:35 ET")).toBeVisible();
  expect(chart.getByText("+1.00%")).toBeVisible();
  fireEvent.click(chart.getByText("All"));
  expect(chart.getByText("Daily")).toBeVisible();
  expect(chart.getByText("$106.00")).toBeVisible();
  expect(chart.getByText("Dec 16, 2026 · 09:45 ET")).toBeVisible();
  const sectors = within(screen.getByRole("region", {name: "Sector performance"}));
  expect(sectors.getAllByText("+8.00%")).toHaveLength(11);
  expect(sectors.getByText(/09:44 ET/)).toBeVisible();
  fireEvent.click(sectors.getByText("1M"));
  expect(sectors.getAllByText("+2.00%")).toHaveLength(11);
  expect(sectors.queryByText(/09:44 ET/)).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "View Nasdaq-100 history"}));
  expect(container.querySelectorAll(".market-candles rect")).toHaveLength(1);
  expect(screen.getByRole("button", {name: "View Nasdaq-100 history"})).toHaveTextContent("$101.00");
  fireEvent.click(screen.getByText("All"));
  const close = {date: payload.session, value: 97};
  rerender(<MarketOverview {...marketProps} data={{...data, expected_session: close.date,
    sectors: data.sectors.map((s, i) => i ? s : {...s, as_of: close.date}),
  }}/>);
  expect(sectors.getByText("Awaiting Dec 16 close")).toBeVisible();
  fireEvent.click(sectors.getByText("1D"));
  expect(sectors.getAllByText("+8.00%")).toHaveLength(10);
  expect(sectors.getByText("+1.00%")).toBeVisible();
  expect(sectors.queryByText(/Awaiting/)).toBeNull();
  rerender(<MarketOverview {...marketProps} data={{...data,
    indicators: data.indicators.map(s => ({...s, history: [...daily, close], as_of: close.date, value: close.value})),
    sectors: data.sectors.map(s => ({...s, as_of: close.date})),
  }}/>);
  expect(screen.getByRole("region", {name: "QQQ history"})).toHaveTextContent("$97.00");
  expect(screen.getByRole("button", {name: /QQQ drawdown/})).toHaveTextContent("-3.00%");
  expect(sectors.getAllByText("+1.00%")).toHaveLength(11);
  expect(requests).toHaveBeenCalledTimes(1);
  expect(daily).toHaveLength(3);
  rerender(<MarketOverview {...marketProps} data={{...data, intraday_enabled: false}}/>);
  expect(screen.queryByText("5 min")).toBeNull();
});

it("fetches SPY history on demand, keeping the current session usable until the selected range is ready", async () => {
  const history = weekdayHistory("2018-01-01", "2026-12-15").map(({date}) => ({
    date, open: 100, low: 99, high: 101, value: 100,
  }));
  const preview = series(history.slice(-63).map(({date, value}) => ({date, value})));
  const data = {...marketData(preview), intraday_enabled: true, partial_history: ["spy"], history_start: {spy: history[0].date}};
  const bars = [
    {date: "2026-12-16T14:30:00Z", open: 100, low: 99, high: 103, value: 102},
    {date: "2026-12-16T14:35:00Z", open: 102, low: 101, high: 106, value: 105},
  ];
  let resolve!: (response: Response) => void;
  const pending = new Promise<Response>(done => { resolve = done; });
  const fetch = vi.fn(async (path: string) => path === "/api/market/history/spy" ? pending
    : Response.json({configured: true, session: "2026-12-16", bars: {spy: bars, qqq: []}}));
  vi.stubGlobal("fetch", fetch);
  render(<MarketOverview {...marketProps} data={data}/>);
  const panel = await screen.findByRole("region", {name: "S&P 500 history"});
  const chart = within(panel);
  const candles = panel.querySelector(".chart-series");
  expect(chart.getByText("$105.00")).toBeVisible();
  expect(chart.getByText("1D")).toHaveAttribute("aria-pressed", "true");
  expect(chart.getByText("All")).toBeVisible();
  expect(chart.getByText("1M")).toBeVisible();
  expect(chart.queryByText("10Y")).toBeNull();
  expect(chart.queryByLabelText("SPY chart overlays")).toBeNull();
  expect(localStorage.getItem("vane.market-spy.v1")).toBeNull();
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expect(chart.getByText("$102.00")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(chart.getByText("1M"));
  await act(async () => { fireEvent.click(chart.getByText("5Y")); });
  expect(chart.getByText("5Y")).toHaveAttribute("aria-busy", "true");
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(panel.querySelector(".chart-series")).toBe(candles);
  expect(chart.getByText("$102.00")).toBeVisible();
  expect(chart.getByText("1D")).toHaveAttribute("aria-pressed", "true");
  await act(async () => resolve(Response.json(series(history))));
  expect(chart.getByText("5Y")).toHaveAttribute("aria-pressed", "true");
  expect(chart.getByLabelText("SPY chart overlays")).toBeVisible();
  expect(chart.getByText("$105.00")).toBeVisible();
});

it.each(["empty", "failed", "stalled"])("falls back to daily SPY when the quote stream is %s", async reason => {
  vi.useFakeTimers();
  const spy = series([{date: "2026-12-14", value: 98}, {date: "2026-12-15", value: 100}]);
  const data = {...marketData(spy), intraday_enabled: true, partial_history: ["spy"]};
  const fetch = vi.fn(async (path: string) => {
    if (path === "/api/market/history/spy") return Response.json(spy);
    if (reason === "failed") throw new Error("Offline");
    if (reason === "stalled") return new Promise(() => {});
    return Response.json({configured: true, session: "2026-12-16", bars: {}});
  });
  vi.stubGlobal("fetch", fetch);
  await act(async () => { render(<MarketOverview {...marketProps} data={data}/>); });
  if (reason === "stalled") {
    expect(fetch).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(1500));
  }
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/market/intraday?stream=1", "/api/market/history/spy"]);
  expect(screen.getByRole("region", {name: "S&P 500 history"})).toHaveTextContent("$100.00");
});

it("keeps both ETF histories idle on a saved visit and retries a longer range without losing 1D", async () => {
  vi.stubEnv("VITE_HOSTED_RESEARCH", "1");
  const prices = [{date: "2026-12-14", value: 98}, {date: "2026-12-15", value: 100}];
  const qqq = {...series(prices, "qqq"), unit: "usd" as const};
  const data = {...marketData(series(prices), qqq), intraday_enabled: true, partial_history: ["spy","qqq"]};
  const bar = {date: "2026-12-16T14:30:00Z", open: 100, low: 99, high: 106, value: 105};
  const history = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(Response.json(qqq));
  const fetch = vi.fn(async (path: string) => path === "/api/market/history/qqq" ? history()
    : Response.json({configured: true, session: "2026-12-16", bars: {spy:[bar], qqq:[bar]}}));
  vi.stubGlobal("fetch", fetch);
  const view = render(<MarketOverview {...marketProps} saved data={data}/>);
  await act(async () => { await fetch.mock.results[0].value; });
  expect(screen.queryByText("$105.00")).toBeNull();
  view.rerender(<MarketOverview {...marketProps} data={data}/>);
  fireEvent.click(screen.getByRole("button", {name: "View Nasdaq-100 history"}));
  const panel = within(screen.getByRole("region", {name: "Nasdaq-100 history"}));
  expect(panel.getByText("$105.00")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(panel.getByText("All"));
  expect(await panel.findByText(/Daily history unavailable/)).toBeVisible();
  expect(panel.getByText("1D")).toHaveAttribute("aria-pressed", "true");
  await act(async () => { fireEvent.click(panel.getByText("All")); });
  expect(panel.getByText("All")).toHaveAttribute("aria-pressed", "true");
  expect(history).toHaveBeenCalledTimes(2);
});

it("keeps delayed bars usable without claiming percentiles when daily history fails", async () => {
  const data = {...marketData(series([{date: "2026-12-15", value: 21}], "vix")),
    intraday_enabled: true, partial_history: ["vix"]};
  const bar = {date: "2026-12-16T14:30:00Z", open: 20, high: 23, low: 19, value: 22};
  vi.stubGlobal("fetch", vi.fn(async (path: string) => path === "/api/market/history/vix"
    ? Response.json({}, {status: 404})
    : Response.json({configured: true, session: "2026-12-16", bars: {spy: [], qqq: [], vix: [bar]}})));
  render(<MarketOverview {...marketProps} data={data}/>);
  fireEvent.click(screen.getByRole("button", {name: "View S&P 500 volatility history"}));
  const panel = within(await screen.findByRole("region", {name: "S&P 500 volatility history"}));
  expect(await panel.findByText(/Daily history unavailable/)).toBeVisible();
  expect(panel.getByText(/09:35 ET · Delayed/)).toBeVisible();
  expect(panel.queryByText("All")).toBeNull();
  expect(panel.queryByLabelText("Historical volatility percentiles")).toBeNull();
});

it("keeps the latest session on screen while a new daily snapshot loads", async () => {
  const spy = series([{date: "2026-12-14", value: 98}, {date: "2026-12-15", value: 100}]);
  const data = {...marketData(spy), intraday_enabled: true, partial_history: ["spy"]};
  const bar = {date: "2026-12-16T20:55:00Z", open: 100, low: 99, high: 106, value: 105};
  const history = vi.fn().mockResolvedValueOnce(Response.json(spy)).mockReturnValue(new Promise(() => {}));
  vi.stubGlobal("fetch", vi.fn(async (path: string) => path === "/api/market/history/spy" ? history()
    : Response.json({configured: true, session: "2026-12-16", bars: {spy: [bar]}})));
  const {rerender} = render(<MarketOverview {...marketProps} data={data}/>);
  const panel = within(await screen.findByRole("region", {name: "S&P 500 history"}));
  fireEvent.click(panel.getByText("All"));
  await act(async () => { fireEvent.click(panel.getByText("1D")); });
  expect(history).toHaveBeenCalledTimes(1);
  expect(panel.getByText("$105.00")).toBeVisible();
  rerender(<MarketOverview {...marketProps} data={{...data, as_of: "2026-12-16T21:01:00Z"}}/>);
  expect(await panel.findByText("Updating chart…")).toBeVisible();
  expect(panel.getByText("$105.00")).toBeVisible();
  expect(panel.getByText("1D")).toHaveAttribute("aria-pressed", "true");
});

it("updates a selected 5Y chart, quotes and drawdowns without changing cached closes", async () => {
  vi.useFakeTimers({toFake:["Date", "setInterval", "clearInterval"]});
  vi.stubGlobal("indexedDB", new IDBFactory());
  vi.setSystemTime(new Date("2026-12-16T14:40:00Z"));
  const history = weekdayHistory("2018-01-01", "2026-12-15").map(({date}, i) => ({
    date, open: 100, high: i ? 101 : 125, low: 99, value: i ? 100 : 125,
  }));
  const data: MarketSnapshot = {
    ...marketData(series(history.slice(-63))), as_of: "2026-12-15T21:00:00Z",
    intraday_enabled: true, partial_history: ["spy"], prior_highs: {spy: history[0]},
  };
  await rememberHistory({snapshot: data.as_of, series: series(history)});
  const bars = [
    {date: "2026-12-16T14:30:00Z", open: 101, low: 98, high: 130, value: 104},
    {date: "2026-12-16T14:35:00Z", open: 104, low: 102, high: 106, value: 105},
  ];
  const requests = vi.fn(async (path: string) => path === "/api/market/month-bars/spy" ? Response.json({bars: []}) : Response.json({
    source: "Yahoo Finance", configured: true, session: "2026-12-16", bars: {spy: bars, qqq: []},
  }));
  vi.stubGlobal("fetch", requests);
  await act(async () => { render(<MarketOverview {...marketProps} data={data}/>, {wrapper: TabCacheProvider}); });
  const chart = within(screen.getByRole("region", {name: "S&P 500 history"}));
  expect(chart.getByRole("link", {name: "Yahoo Finance"})).toBeVisible();
  expect(chart.queryByText("Tiingo")).toBeNull();
  fireEvent.click(chart.getByText("1M"));
  await chart.findByLabelText("SPY chart overlays");
  expect(chart.getByText("Daily")).toBeVisible();
  fireEvent.keyDown(chart.getByRole("img"), {key: "End"});
  expect(chart.getByLabelText("Candle prices")).toHaveTextContent("O101.00H130.00L98.00C105.00");
  fireEvent.click(chart.getByText("5Y"));
  expect(chart.getByText("$105.00")).toBeVisible();
  expect(chart.getByText("+5.00% 1D")).toBeVisible();
  expect(chart.getByText(/Dec 16, 2026 · 09:40 ET/)).toBeVisible();
  const drawdown = screen.getByRole("button", {name: /SPY drawdown/});
  expect(drawdown).toHaveTextContent("-16.00%");
  bars.push({date: "2026-12-16T14:40:00Z", open: 105, low: 103, high: 111, value: 110});
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(chart.getByText("5Y")).toHaveAttribute("aria-pressed", "true");
  expect(chart.getByText("$110.00")).toBeVisible();
  expect(chart.getByText("+10.00% 1D")).toBeVisible();
  expect(chart.getByText(/Dec 16, 2026 · 09:45 ET/)).toBeVisible();
  expect(screen.getByRole("button", {name: "View S&P 500 history"})).toHaveTextContent("S&P 500$110.00+10.00%");
  expect(drawdown).toHaveTextContent("-12.00%");
  fireEvent.click(drawdown);
  const dip = within(screen.getByRole("region", {name: "SPY drawdown history"}));
  expect(dip.queryByText("1D")).toBeNull();
  expect(dip.getByText("-12.00%")).toBeVisible();
  expect(dip.getByLabelText("Drawdown details")).toHaveTextContent("Latest price$110.00All-time high$125.00");
  expect(dip.getByText("Dec 16, 2026 · 09:45 ET")).toBeVisible();
  fireEvent.keyDown(dip.getByRole("img"), {key: "ArrowLeft"});
  expect(dip.getByLabelText("Drawdown details")).toHaveTextContent("Close$100.00");
  expect(dip.queryByText(/09:45 ET/)).toBeNull();
  expect(requests.mock.calls.map(([path]) => path)).toEqual([
    "/api/market/intraday?stream=1", "/api/market/month-bars/spy", "/api/market/intraday?stream=1",
  ]);
  expect((await readHistory("spy", data.as_of))?.history).toEqual(history);
  expect(data.indicators[0].history).toHaveLength(63);
});

it("picks up an intraday feed on an unchanged daily summary and falls back on failure", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-16T14:40:00Z"));
  const data: MarketSnapshot = {
    ...marketData(series([{date: "2026-12-15", value: 100}])), as_of: "2026-12-15T21:00:00Z", partial_history: [],
  };
  localStorage.setItem("disclosed.market-summary.v1", JSON.stringify(data));
  const requests = vi.fn(async (path: string) => path === "/api/market/summary"
    ? Response.json(data) : Response.json({detail: "No quotes"}, {status: 503}));
  vi.stubGlobal("fetch", requests);
  function Dashboard() {
    return <MarketOverview {...useMarket(true)}/>;
  }
  await act(async () => { render(<Dashboard/>); });
  expect(requests.mock.calls.map(([path]) => path)).toEqual(["/api/market/summary"]);
  data.intraday_enabled = true;
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(screen.getByText(/Intraday prices unavailable/)).toBeVisible();
  expect(screen.getByRole("region", {name: "S&P 500 history"})).toHaveTextContent("$100.00");
  await act(async () => vi.advanceTimersByTimeAsync(300_000));
  expect(requests.mock.calls.filter(([path]) => path === "/api/market/intraday?stream=1")).toHaveLength(2);
});

it("keeps provider notes off the market page while reporting refresh failures", () => {
  const data: MarketSnapshot = {
    as_of: "2026-12-11", indicators: [], sectors: [],
    warnings: ["SPY: showing the saved close.", "QQQ: showing the saved close."],
  };
  render(<MarketOverview {...marketProps} data={data} error="Offline"/>);
  expect(screen.queryByText(/Data notes/i)).not.toBeInTheDocument();
  expect(screen.queryAllByText(/showing the saved close/i)).toHaveLength(0);
  expect(screen.getByRole("alert")).toHaveTextContent("Market refresh failed. Offline");
});

it("shows chart history and source links without captions and opens the exact TradingView charts", () => {
  const data: MarketSnapshot = {
    as_of: "2026-12-09", warnings: [],
    indicators: indicators.map(([id, label]) => ({
      id, label, unit: id === "cape" ? "multiple" : "index", value: 100, change: 1, change_pct: 1,
      as_of: id === "cape" ? "2026-12-01" : "2026-12-09",
      history: id === "cape"
        ? [{date: "2026-11-01", value: 99}, {date: "2026-12-01", value: 100}]
        : [{date: "2026-12-08", value: 99}, {date: "2026-12-09", value: 100}],
      source: "Original source", source_url: `https://example.com/${id}`,
      note: "Provider methodology",
    })),
    sectors: sectorTickers.map((ticker, i) => ({
      ticker, name: ticker, as_of: "2026-12-09", day_pct: i, month_pct: -i, ytd_pct: 0,
    })),
  };
  render(<MarketOverview {...marketProps} data={data}/>);
  const metrics = screen.getByRole("region", { name: "Market indicators" });
  expect(within(metrics).queryByRole("button", {name: /10-year Treasury|Yield curve|Fed funds rate/})).toBeNull();
  expect(within(metrics).getAllByRole("button", {name: /P\/E history/})).toHaveLength(1);
  expect(metrics.querySelector("[title], svg title")).toBeNull();
  for (const [id, label, symbol] of indicators) {
    fireEvent.click(screen.getByRole("button", { name: `View ${label} history` }));
    const panel = within(screen.getByRole("region", { name: `${label} history` }));
    expect(panel.getByRole("img")).toBeVisible();
    expect(panel.queryByText("Provider methodology")).not.toBeInTheDocument();
    if (id === "cape") {
      expect(panel.getByRole("group", {name: "Historical valuation percentiles"})).toBeVisible();
    }
    if (id !== "vix" && id !== "vxn") {
      expect(panel.queryByText("Volatility percentile")).not.toBeInTheDocument();
    }
    const chart = panel.getByRole("link", { name: `View ${label} on TradingView` });
    expect(chart).toHaveAttribute("href", `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`);
    expect(chart).toHaveAttribute("target", "_blank");
    expect(panel.getByRole("link", { name: "Original source" })).toHaveAttribute("href", `https://example.com/${id}`);
  }
  fireEvent.click(screen.getByRole("button", { name: "1M" }));
  for (const ticker of sectorTickers) {
    const link = screen.getByRole("link", { name: `View ${ticker} on TradingView` });
    expect(link).toHaveAttribute("href", `https://www.tradingview.com/chart/?symbol=AMEX%3A${ticker}`);
    expect(link.closest("[title]")).toBeNull();
  }
});

function series(history: Observation[], id = "spy"): Indicator {
  const latest = history[history.length - 1];
  return {
    id, label: indicators.find(row => row[0] === id)![1],
    unit: id === "cape" ? "multiple" : id === "spy" ? "usd" : "index",
    value: latest.value, as_of: latest.date, change: 1, change_pct: 1, history,
    source: "Original source", source_url: "https://example.com", note: null,
  };
}

function weekdayHistory(start: string, finish: string) {
  const history: Observation[] = [];
  const end = new Date(finish);
  for (const day = new Date(start); day <= end; day.setUTCDate(day.getUTCDate() + 1)) {
    if (day.getUTCDay() === 0 || day.getUTCDay() === 6) continue;
    history.push({date: day.toISOString().slice(0, 10), value: 100 + history.length / 10});
  }
  return history;
}

function marketData(...items: Indicator[]): MarketSnapshot {
  return { as_of: "2026-12-11T21:00:00Z", indicators: items, sectors: [], warnings: [] };
}

function putCall(history: Observation[], change: number | null): Indicator {
  return {
    id: "put_call", label: "Put/call ratio", unit: "ratio", history, change, change_pct: null,
    as_of: history.at(-1)?.date ?? null, value: history.at(-1)?.value ?? null,
    source: "Cboe", source_url: "https://www.cboe.com/", note: null,
  };
}

it("opens daily put/call history on demand with a unitless change and equal-volume guide", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-11T22:00:00Z"));
  const history = weekdayHistory("2026-06-01", "2026-12-10").map(({date}, i) => ({date, value: .8 + i % 9 / 100}));
  history.push({date: "2026-12-11", value: .9});
  const ratio = putCall(history, .9 - history.at(-2)!.value);
  const preview = {...ratio, history: history.slice(-28)};
  const fetch = vi.fn(async () => Response.json(ratio));
  vi.stubGlobal("fetch", fetch);
  render(<MarketOverview {...marketProps} data={{...marketData(preview), partial_history: ["put_call"]}}/>);
  const row = screen.getByRole("button", {name: "View Put/call ratio history"});
  const delta = "+" + ratio.change!.toFixed(2);
  expect(row).toHaveTextContent("Cboe total · Daily");
  expect(within(row).getByText("0.90")).toBeVisible();
  expect(within(row).getByText(delta)).toBeVisible();
  expect(row.querySelector(".market-spark")).toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalled();
  fireEvent.click(row);
  const panel = await screen.findByRole("region", {name: "Put/call ratio history"});
  expect(fetch).toHaveBeenCalledWith("/api/market/history/put_call", expect.anything());
  const chart = within(panel);
  expect(chart.getByText(delta)).toBeVisible();
  expect(panel.querySelector(".market-reading strong")).toHaveTextContent("0.90");
  expect(chart.queryByText(/puts per 100 calls|means equal volume/)).toBeNull();
  expect(chart.getByRole("link", {name: "Cboe"})).toHaveAttribute("href", ratio.source_url);
  expect(panel.querySelector(".market-y-labels")).toHaveTextContent("1.00");
  expect(panel.querySelector(".market-chart-grid.reference")).toBeInTheDocument();
  expect(chart.getByRole("button", {name: "All", pressed: true})).toBeVisible();
  fireEvent.click(chart.getByRole("button", {name: "1M"}));
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expectCursorDate("Nov 11, 2026");
  expect(chart.queryByText(delta)).toBeNull();
  fireEvent.click(chart.getByRole("button", {name: "All"}));
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expectCursorDate("Jun 1, 2026");
  expect(panel.querySelector(".market-reading strong")).toHaveTextContent("0.80");
});

it("opens five years of put/call ratios and reuses the complete archive across ranges and visits", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-11T22:00:00Z"));
  vi.stubGlobal("indexedDB", new IDBFactory());
  const history = weekdayHistory("2012-06-01", "2026-12-11").map(({date}, i) => ({date, value: .7 + i % 50 / 100}));
  const ratio = putCall(history, .01);
  const preview = {...ratio, history: history.slice(-28)};
  const data = {...marketData(preview), partial_history: ["put_call"], history_start: {put_call: history[0].date}};
  await rememberHistory({snapshot: data.as_of, series: {...ratio, history: history.slice(-70)}});
  const fetch = vi.fn(async () => Response.json(ratio, {headers: {"X-Market-Snapshot": data.as_of}}));
  vi.stubGlobal("fetch", fetch);
  const view = <MarketOverview {...marketProps} data={data}/>;
  const first = render(view);
  const open = async () => {
    fireEvent.click(screen.getByRole("button", {name: "View Put/call ratio history"}));
    return within(await screen.findByRole("region", {name: "Put/call ratio history"}));
  };
  const chart = await open();
  const periods = chart.getByRole("group", {name: "Chart period"});
  expect(within(periods).getAllByRole("button").map(b => b.textContent))
    .toEqual(["1M", "3M", "1Y", "2Y", "5Y", "10Y", "All"]);
  expect(chart.getByRole("button", {name: "5Y", pressed: true})).toBeVisible();
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expect(chart.getByText("Dec 13 – Dec 17, 2021")).toBeVisible();
  expect(chart.getByText("Dec 17, 2021", {selector: ".market-cursor time"})).toBeVisible();
  fireEvent.click(chart.getByRole("button", {name: "10Y"}));
  fireEvent.keyDown(chart.getByRole("img"), {key: "Home"});
  expect(chart.getByText("Dec 12 – Dec 30, 2016")).toBeVisible();
  expect(chart.getByText("Dec 2016", {selector: ".market-cursor time"})).toBeVisible();
  first.unmount();
  render(view);
  const reopened = await open();
  fireEvent.click(reopened.getByRole("button", {name: "All"}));
  fireEvent.keyDown(reopened.getByRole("img"), {key: "Home"});
  expect(reopened.getByText("Jun 1 – Jun 29, 2012")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("plots put/call averages by range and keeps the daily quote separate while exploring them", () => {
  const history = weekdayHistory("1995-09-27", "2026-12-18").map(({date}) => ({date, value: .9}));
  history.push(
    {date: "2026-12-21", value: .76}, {date: "2026-12-22", value: .89},
    {date: "2026-12-23", value: .72}, {date: "2026-12-24", value: .61},
  );
  const {container} = render(<MarketHistory indicator={putCall(history, -.11)}/>);
  const chart = screen.getByRole("img");
  const choose = (name: string) => fireEvent.click(screen.getByRole("button", {name}));
  const average = () => container.querySelector(".market-ratio-average");
  const quote = () => {
    expect(container.querySelector(".market-reading strong")).toHaveTextContent("0.61");
    expect(screen.getByText("-0.11")).toBeVisible();
    expect(screen.getByText("Daily · Dec 24, 2026")).toBeVisible();
    expect(container.querySelector(".market-chart-grid.reference")).toBeInTheDocument();
  };
  for (const range of ["2Y", "5Y"]) {
    choose(range);
    expect(average()).toHaveTextContent("Weekly average 0.75");
    expect(average()).toHaveTextContent("Dec 21 – Dec 24, 2026");
    fireEvent.keyDown(chart, {key: "ArrowLeft"});
    expect(average()).toHaveTextContent("Weekly average 0.90");
    expect(average()).toHaveTextContent("Dec 14 – Dec 18, 2026");
    quote();
  }
  for (const range of ["10Y", "30Y", "All"]) {
    choose(range);
    expect(average()).toHaveTextContent("Monthly average 0.87");
    expect(average()).toHaveTextContent("Dec 1 – Dec 24, 2026");
    fireEvent.keyDown(chart, {key: "ArrowLeft"});
    expect(average()).toHaveTextContent("Nov 2 – Nov 30, 2026");
    quote();
  }
  expect(container.querySelector(".market-chart-line")!.getAttribute("d")!.match(/[ML]/g)).toHaveLength(376);
  fireEvent.blur(chart);
  expect(average()).toHaveTextContent("Monthly average 0.87");
  for (const range of ["1Y", "3M", "1M"]) {
    choose(range);
    expect(average()).toBeNull();
    fireEvent.keyDown(chart, {key: "ArrowLeft"});
    expectCursorDate("Dec 23, 2026");
    expect(container.querySelector(".market-reading strong")).toHaveTextContent("0.72");
  }
});

it("replaces a saved four-day put/call summary when the same publication adds years of history", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-11T22:00:00Z"));
  const history = weekdayHistory("2020-12-01", "2026-12-11").map(({date}) => ({date, value: .92}));
  const ratio = putCall(history, 0);
  const saved = {...marketData({...ratio, history: history.slice(-4)}), partial_history: []};
  localStorage.setItem("disclosed.market-summary.v1", JSON.stringify(saved));
  const summary = {...marketData({...ratio, history: history.slice(-28)}),
    partial_history: ["put_call"], history_start: {put_call: history[0].date}};
  const fetch = vi.fn(async (path: string) => Response.json(path === "/api/market/summary" ? summary : ratio));
  vi.stubGlobal("fetch", fetch);
  function Dashboard() {
    return <MarketOverview {...useMarket(true)}/>;
  }
  render(<Dashboard/>);
  fireEvent.click(screen.getByRole("button", {name: "View Put/call ratio history"}));
  expect(screen.queryByRole("group", {name: "Chart period"})).toBeNull();
  expect(await screen.findByRole("button", {name: "5Y", pressed: true})).toBeVisible();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual(["/api/market/summary", "/api/market/history/put_call"]);
  expect(JSON.parse(localStorage.getItem("disclosed.market-summary.v1")!)).toEqual(summary);
});

it("handles missing, single and stale put/call observations without inventing a trend", () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-11T22:00:00Z"));
  const {rerender} = render(<MarketOverview {...marketProps} data={marketData()}/>);
  const row = screen.getByRole("button", {name: "View Put/call ratio history"});
  expect(row).toHaveTextContent("——");
  fireEvent.click(row);
  expect(screen.getByText("Market history is unavailable.")).toBeVisible();
  const latest = {date: "2026-12-10", value: 1};
  const data = {...marketData(putCall([latest], null)), expected_session: "2026-12-11"};
  rerender(<MarketOverview {...marketProps} data={data}/>);
  expect(row).toHaveTextContent("As of Dec 10");
  expect(row.querySelector(".market-spark")).toBeNull();
  const chart = within(screen.getByRole("region", {name: "Put/call ratio history"}));
  expect(chart.getByText("1.00")).toBeVisible();
  expect(chart.getByText(/at least two daily readings/)).toBeVisible();
  expect(chart.queryByRole("img")).toBeNull();
  const updated = putCall([latest, {date: "2026-12-11", value: .98}], -.02);
  rerender(<MarketOverview {...marketProps} data={{...data, indicators: [updated]}}/>);
  expect(row).toHaveTextContent("Cboe total · Daily");
  expect(within(row).getByText("-0.02")).toBeVisible();
  expect(chart.getByRole("img")).toBeVisible();
  expect(chart.queryByRole("group", {name: "Chart period"})).toBeNull();
  vi.setSystemTime(new Date("2026-12-19T22:00:00Z"));
  rerender(<MarketOverview {...marketProps} data={{...data, indicators: [updated]}}/>);
  expect(row).toHaveTextContent("——");
  expect(screen.queryByRole("region", {name: "Put/call ratio history"})).toBeNull();
});

it("opens the CTA model from SPX on demand and keeps the same daily score across periods", async () => {
  const history = weekdayHistory("2023-01-03", "2026-12-11");
  // Only the 12M trend is positive at the latest close. The other three signals are flat.
  const plateau = history.at(-180)!.value;
  for (const point of history.slice(-180)) point.value = plateau;
  const spx = {...series(history, "vix"), id: "spx"};
  const preview = {...spx, history: history.slice(-280)};
  const fetch = vi.fn(async () => Response.json(spx));
  vi.stubGlobal("fetch", fetch);
  render(<MarketOverview {...marketProps} data={{...marketData(preview), partial_history: ["spx"]}}/>);
  const tile = screen.getByRole("button", {name: "View CTA positioning history"});
  expect(tile).toHaveTextContent("25.00");
  expect(fetch).not.toHaveBeenCalled();
  fireEvent.click(tile);
  const region = await screen.findByRole("region", {name: "CTA positioning history"});
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith("/api/market/history/spx", expect.anything());
  const chart = within(region);
  expect(chart.getByRole("heading", { name: "CTA positioning" })).toBeVisible();
  expect(chart.getByText("25.00")).toBeVisible();
  expect(chart.getByText("Long")).toBeVisible();
  expect(chart.queryByLabelText("SPX trend model inputs")).toBeNull();
  expect(region).not.toHaveTextContent(/-100 Short|0 Neutral|\+100 Long/);
  expect(chart.getByRole("button", {name:"1Y", pressed:true})).toBeVisible();
  const latest = region.querySelector(".market-reading")!.textContent;
  fireEvent.click(chart.getByText("All"));
  expect(region.querySelector(".market-reading")!.textContent).toBe(latest);
  const plot = chart.getByRole("img");
  fireEvent.keyDown(plot, {key: "Home"});
  expect(chart.getByText("SPX 125.20")).toBeVisible();
  expect(chart.getByText("100.00")).toBeVisible();
  expect(region).not.toHaveTextContent(/3M return|6M return|12M return|SMA crossover|3M volatility/);
  fireEvent.blur(plot);
  expect(region.querySelector(".market-reading")!.textContent).toBe(latest);
  expect(chart.queryByRole("link")).toBeNull();
});

it("reuses SPX history for the CTA preview and chart when an older server sends too few closes", async () => {
  const history = weekdayHistory("2023-01-03", "2026-12-11");
  const spx = {...series(history, "vix"), id: "spx"};
  const preview = {...spx, history: history.slice(-154)};
  const fetch = vi.fn(async () => Response.json(spx));
  vi.stubGlobal("fetch", fetch);
  render(<MarketOverview {...marketProps} data={{...marketData(preview), partial_history: ["spx"]}}/>, {wrapper: TabCacheProvider});
  const tile = screen.getByRole("button", {name: "View CTA positioning history"});
  expect(await within(tile).findByText("100.00")).toBeVisible();
  fireEvent.click(tile);
  const region = await screen.findByRole("region", {name: "CTA positioning history"});
  expect(within(region).getByText("100.00")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});

function sentimentSeries(): Indicator {
  const history = [
    { date: "2026-11-11", value: 68, rating: "greed" },
    { date: "2026-12-04", value: 50, rating: "neutral" },
    { date: "2026-12-10", value: 30, rating: "fear" },
    { date: "2026-12-11", value: 24.96, rating: "extreme fear" },
  ];
  return {
    ...series(history, "vix"), id: "fear_greed", label: "CNN Fear & Greed", change: -5.04,
    rating: "extreme fear", source: "CNN via whit3rabbit", source_url: "https://github.com/whit3rabbit/fear-greed-data",
  };
}

it("reveals a chart below the highlights or above the viewport without moving a visible chart", () => {
  vi.stubGlobal("innerHeight", 800);
  const chart = document.createElement("section");
  chart.scrollIntoView = vi.fn();
  const bounds = vi.spyOn(chart, "getBoundingClientRect");
  for (const [top, calls] of [[240, 0], [510, 1], [-110, 2]]) {
    bounds.mockReturnValue(new DOMRect(0, top, 350, 520));
    revealChart(chart);
    expect(chart.scrollIntoView).toHaveBeenCalledTimes(calls);
  }
});

it("groups drawdowns and sentiment by market above the shared chart", () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-11T21:30:00Z"));
  const spy = series([{date: "2025-11-03", value: 200}, {date: "2026-12-11", value: 190}]);
  const qqq = {...series([{date: "2026-12-01", value: 300}, {date: "2026-12-11", value: 270}]), id: "qqq"};
  render(<MarketOverview {...marketProps} data={marketData(spy, qqq, sentimentSeries())}/>);
  const stocks = screen.getByRole("region", {name: "U.S. stocks"});
  const crypto = screen.getByRole("region", {name: "Crypto"});
  const chart = screen.getByRole("region", {name: "S&P 500 history"});
  expect(stocks).toAppearBefore(chart);
  expect(crypto).toAppearBefore(chart);
  expect(within(stocks).queryByText("Close")).toBeNull();
  const sp = within(stocks).getByRole("button", {name: /SPY drawdown/});
  const nasdaq = within(stocks).getByRole("button", {name: /QQQ drawdown/});
  const sentiment = within(stocks).getByRole("button", {name: /CNN Fear & Greed/});
  expect(within(crypto).getByRole("button", {name: /BTC drawdown/})).toBeDisabled();
  expect(within(crypto).getByRole("button", {name: /Crypto Fear & Greed/})).toBeDisabled();
  expect(sp).toHaveTextContent("-5.00%");
  expect(sp).toHaveTextContent("$200.00");
  expect(sp).toHaveTextContent("Nov 3, 2025");
  expect(nasdaq).toHaveTextContent("-10.00%");
  expect(nasdaq).toHaveTextContent("$300.00");
  expect(nasdaq).toHaveTextContent("Dec 1");
  fireEvent.click(nasdaq);
  expect(nasdaq).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(sentiment);
  expect(nasdaq).toHaveAttribute("aria-pressed", "false");
  expect(sentiment).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("region", {name: "CNN Fear & Greed history"})).toBeVisible();
});

it("uses the published sentiment category, even when rounding, and compares only with earlier observations", () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-12T01:00:00Z"));
  render(<MarketOverview {...marketProps} data={marketData(sentimentSeries())}/>);
  const button = screen.getByRole("button", { name: /CNN Fear & Greed/ });
  expect(button).toHaveTextContent(/25\.0\s*Extreme fear/);
  expect(button).toHaveTextContent("-5.04 pts");
  fireEvent.click(button);
  const panel = within(screen.getByRole("region", { name: "CNN Fear & Greed history" }));
  expect(panel.getByRole("link", {name: "CNN via whit3rabbit"})).toHaveAttribute("href", sentimentSeries().source_url);
  const comparisons = panel.getByLabelText("Earlier sentiment");
  expect(comparisons).toHaveTextContent("Previous close30.0 Fear");
  expect(comparisons).toHaveTextContent("1 week ago50.0 Neutral");
  expect(comparisons).toHaveTextContent("30 days ago68.0 Greed");
  fireEvent.keyDown(panel.getByRole("img"), { key: "ArrowLeft" });
  expectCursorDate("Dec 10, 2026");
  expect(comparisons).toHaveTextContent("Previous close—");
  expect(panel.queryByText("Extreme fear")).toBeNull();
});

it("dates a lagging sentiment score and hides expired scores without disabling price history", () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-14T21:30:00Z"));
  const prices = series([{ date: "2026-12-14", value: 101 }]);
  const props = { ...marketProps, data: marketData(prices, sentimentSeries()) };
  const view = render(<MarketOverview {...props}/>);
  const button = screen.getByRole("button", { name: /CNN Fear & Greed/ });
  expect(button).toHaveTextContent("As of Dec 11");
  vi.setSystemTime(new Date("2026-12-19T21:30:00Z"));
  view.rerender(<MarketOverview {...props}/>);
  expect(button).toBeDisabled();
  expect(button).not.toHaveTextContent("Extreme fear");
  expect(screen.getByRole("button", { name: "View S&P 500 history" })).toBeEnabled();
});

it("waits for earlier records before showing drawdowns and triggering dips on a partial overview", () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-11T21:30:00Z"));
  const qqq = {...series([{date: "2026-12-11", value: 90}]), id: "qqq"};
  const spx = {...qqq, id: "spx", unit: "index" as const};
  const data = {...marketData(qqq, spx), partial_history: ["qqq", "spx"]};
  const view = render(<MarketOverview {...marketProps} data={data}/>);
  const tile = screen.getByRole("button", {name: /QQQ drawdown/});
  const dips = screen.getByRole("region", {name: "SPX dip signals"});
  expect(tile).toBeDisabled();
  expect(dips).toHaveTextContent("Unavailable");
  const prior_highs = {qqq: {date: "2024-01-02", value: 120}, spx: {date: "2024-01-02", value: 105}};
  view.rerender(<MarketOverview {...marketProps} data={{...data, prior_highs}}/>);
  expect(tile).toHaveTextContent("-25.00%");
  expect(tile).toHaveTextContent("$120.00");
  expect(dips).toHaveTextContent("Regular add");
});

it("opens independent drawdowns with the peak, high date and close for the selected day across chart periods", () => {
  const history = weekdayHistory("2023-01-03", "2026-12-11");
  history[0].value = 250;
  history.at(-2)!.value = 225;
  history.at(-1)!.value = 200;
  const spy = series(history);
  const qqq = series([...history.slice(0,-1), {date: "2026-12-11", value: 255}], "qqq");
  qqq.unit = "usd";
  render(<MarketOverview {...marketProps} data={marketData(spy, qqq)}/>);
  const button = screen.getByRole("button", { name: /SPY drawdown/ });
  expect(button).toHaveTextContent("-20.00%");
  fireEvent.click(button);
  const panel = within(screen.getByRole("region", {name: "SPY drawdown history"}));
  fireEvent.click(panel.getByRole("button", {name: "1Y"}));
  const details = panel.getByLabelText("Drawdown details");
  expect(details).toHaveTextContent("Close$200.00All-time high$250.00High dateJan 3, 2023");
  fireEvent.keyDown(panel.getByRole("img"), {key: "ArrowLeft"});
  expect(panel.getByText("-10.00%")).toBeVisible();
  expect(details).toHaveTextContent("Close$225.00");
  const other = screen.getByRole("button", {name: /QQQ drawdown/});
  expect(other).toHaveTextContent("0.00%");
  fireEvent.click(other);
  expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("All-time high$255.00High dateDec 11, 2026");
  expect(button).toHaveAttribute("aria-pressed", "false");
});

it("shows the interval at rest and candle prices only during keyboard, pointer or touch inspection", () => {
  // A 360px plot fits monthly bars for five years, but not every second week.
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(360);
  const history = weekdayHistory("2018-12-11", "2026-12-11").map(point => ({
    date: point.date, open: 100, high: 104, low: 99, value: 102,
  }));
  Object.assign(history.at(-2)!, { open: 110, high: 111, low: 95, value: 99 });
  Object.assign(history.at(-1)!, { open: 102, high: 106, low: 101, value: 105 });
  render(<MarketHistory indicator={series(history)}/>);
  expect(screen.getByRole("button", { name: "Candlestick chart", pressed: true })).toBeVisible();
  expect(screen.getByRole("button", { name: "5Y", pressed: true })).toBeVisible();
  const chart = screen.getByRole("img", { name: /Monthly candlesticks/ });
  expect(chart.querySelectorAll("rect")).toHaveLength(61);
  const details = () => screen.queryByRole("group", {name: "Candle prices"});
  expect(details()).toBeNull();
  expect(screen.getByText("Monthly")).toBeVisible();
  expect(screen.getByText("Dec 1 – Dec 11, 2026")).toBeVisible();
  expect(screen.getByText("+5.00%")).toBeVisible();
  fireEvent.keyDown(chart, {key: "End"});
  expect(details()).toHaveTextContent("O100.00H111.00L95.00C105.00");
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  expect(screen.getByText("Nov 2 – Nov 30, 2026")).toBeVisible();
  expect(screen.getByText("Nov 30, 2026", {selector: "time"})).toHaveAttribute("datetime", "2026-11-30");
  fireEvent.click(screen.getByRole("button", {name: "1M"}));
  expect(details()).toBeNull();
  expect(screen.getByText("Daily")).toBeVisible();
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  expect(details()).toHaveTextContent("O110.00H111.00L95.00C99.00");
  expect(screen.getByText("-10.00%")).toBeVisible();
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(20, 0, 500, 200));
  fireEvent(chart, new MouseEvent("pointermove", {clientX: 20, bubbles: true}));
  expectCursorDate("Nov 11, 2026");
  expect(details()).toHaveTextContent("O100.00H104.00L99.00C102.00");
  fireEvent(chart, Object.assign(new MouseEvent("pointerout", { bubbles: true }), { pointerType: "touch" }));
  expectCursorDate("Nov 11, 2026");
  expect(details()).toBeVisible();
  fireEvent.pointerOut(chart);
  expect(details()).toBeNull();
  expect(screen.queryByRole("time", {hidden: true})).toBeNull();
  expect(screen.getByText("Dec 11, 2026")).toBeVisible();
  fireEvent(chart, new MouseEvent("pointerdown", {clientX: 20, bubbles: true}));
  expectCursorDate("Nov 11, 2026");
  fireEvent(chart, new MouseEvent("pointerdown", {clientX: 520, bubbles: true}));
  expectCursorDate("Dec 11, 2026");
  expect(details()).toHaveTextContent("O102.00H106.00L101.00C105.00");
  fireEvent.pointerCancel(chart);
  expect(details()).toBeNull();
});

it("keeps SPY daily EMAs aligned with the selected close across candle intervals and area charts", () => {
  // A flat history followed by two $151 closes makes the daily EMA steps explicit.
  const history = weekdayHistory("2020-01-01", "2026-12-11").map(({date}) => ({
    date, open: 100, low: 99, high: 152, value: date >= "2026-12-10" ? 151 : 100,
  }));
  render(<MarketHistory indicator={series(history)}/>);
  const short = screen.getByRole("button", {name: "50-day exponential moving average", pressed: true});
  const long = screen.getByRole("button", {name: "200-day exponential moving average", pressed: true});
  const chart = screen.getByRole("img", {name: /2 weeks candlesticks/});
  function checkAverages(fifty: string, twoHundred: string) {
    expect(chart.querySelectorAll("path[data-average]")).toHaveLength(2);
    expect(short).toHaveTextContent(fifty);
    expect(long).toHaveTextContent(twoHundred);
  }
  checkAverages("$103.92", "$101.01");
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  checkAverages("$100.00", "$100.00");
  fireEvent.click(screen.getByRole("button", {name: "1Y"}));
  expect(chart).toHaveAccessibleName(/Weekly candlesticks/);
  checkAverages("$103.92", "$101.01");
  fireEvent.click(screen.getByRole("button", {name: "1M"}));
  expect(chart).toHaveAccessibleName(/Daily candlesticks/);
  checkAverages("$103.92", "$101.01");
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  checkAverages("$102.00", "$100.51");
  fireEvent.click(screen.getByRole("button", {name: "Area chart"}));
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  checkAverages("$102.00", "$100.51");
});

it("shares independent EMA settings across SPY and QQQ prices and omits them on drawdowns", () => {
  const history = weekdayHistory("2024-01-02", "2026-12-11");
  const qqq = {...series(history, "qqq"), unit: "usd" as const};
  render(<MarketOverview {...marketProps} data={marketData(series(history), qqq)}/>);
  const ema = (days: number) => screen.getByRole("button", {name: days + "-day exponential moving average"});
  fireEvent.click(ema(50));
  expect(JSON.parse(localStorage.getItem("vane.equity-overlays.v1")!)).toEqual({50: false, 200: true});
  fireEvent.click(screen.getByRole("button", {name: "View Nasdaq-100 history"}));
  expect(ema(50)).toHaveAttribute("aria-pressed", "false");
  expect(ema(200)).toHaveAttribute("aria-pressed", "true");
  const chart = screen.getByRole("img");
  expect(chart.querySelector('path[data-average="50"]')).toBeNull();
  expect(chart.querySelector('path[data-average="200"]')).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name: /QQQ drawdown/}));
  expect(screen.queryByRole("button", {name: /exponential moving average/})).toBeNull();
  expect(screen.getByRole("img").querySelector("path[data-average]")).toBeNull();
});

it("remembers the chart style and keeps all daily closes accessible in the area view", () => {
  const history = weekdayHistory("2025-01-01", "2026-03-31").map(point => ({
    ...point, open: point.value, high: point.value + 1, low: point.value - 1,
  }));
  const view = render(<MarketHistory indicator={series(history)}/>);
  fireEvent.click(screen.getByRole("button", {name: "1M"}));
  expect(screen.getByRole("img").querySelectorAll("rect")).toHaveLength(22);
  fireEvent.click(screen.getByRole("button", {name: "Area chart"}));
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
  expect(screen.getByRole("button", {name: "1M", pressed: true})).toBeVisible();
  fireEvent.keyDown(screen.getByRole("img"), {key: "ArrowLeft"});
  expectCursorDate("Mar 30, 2026");
  view.unmount();
  render(<MarketHistory indicator={series(history, "vix")}/>);
  expect(screen.getByRole("button", {name: "Area chart", pressed: true})).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "Candlestick chart"}));
  expect(screen.queryByLabelText("Candle prices")).toBeNull();
  fireEvent.keyDown(screen.getByRole("img"), {key: "End"});
  expect(screen.getByLabelText("Candle prices")).toBeVisible();
  expect(screen.getByText("Volatility percentile")).toBeVisible();
});

it("keeps the axis date when a candle is unavailable and skips the empty slot on key presses", () => {
  const history = [
    {date: "2026-12-09", open: 99, low: 98, high: 101, value: 100},
    {date: "2026-12-10", value: 103},
    {date: "2026-12-11", open: 102, low: 100, high: 105, value: 105},
  ];
  render(<MarketHistory indicator={series(history, "vxn")}/>);
  const chart = screen.getByRole("img", {name: /Daily candlesticks/});
  expect(chart.querySelectorAll("rect")).toHaveLength(2);
  expect(screen.getByText("Dec 10")).toBeVisible();
  fireEvent.keyDown(chart, { key: "ArrowLeft" });
  expectCursorDate("Dec 9, 2026");
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 300, 200));
  fireEvent(chart, new MouseEvent("pointermove", {clientX: 150, bubbles: true}));
  expect(screen.queryByRole("time", {hidden: true})).toBeNull();
  fireEvent.keyDown(chart, {key: "End"});
  expectCursorDate("Dec 11, 2026");
  fireEvent.keyDown(chart, {key: "Home"});
  expectCursorDate("Dec 9, 2026");
});

it("falls back to the latest close when the last candle has incomplete prices", () => {
  const history = [
    {date: "2026-12-09", open: 99, low: 98, high: 101, value: 100},
    {date: "2026-12-10", open: 99, low: 98, high: 104, value: 103},
    {date: "2026-12-11", open: 102, value: 105},
  ];
  render(<MarketHistory indicator={series(history)}/>);
  expect(screen.queryByLabelText("Chart type")).toBeNull();
  expect(screen.getByText("$105.00")).toBeVisible();
  expect(screen.getByRole("img").querySelector("path")).toBeInTheDocument();
});

it("defaults daily history to five years with distinct year labels and keeps each trading day selectable", () => {
  const history = weekdayHistory("2018-12-11", "2026-12-11");
  render(<MarketHistory indicator={series(history)}/>);
  expect(screen.queryByRole("group", {name: "Chart type"})).toBeNull();
  const periods = within(screen.getByRole("group", {name: "Chart period"}));
  expect(periods.getAllByRole("button").map(button => button.textContent)).toEqual(["1Y", "2Y", "5Y", "All"]);
  expect(periods.getByRole("button", {name: "5Y", pressed: true})).toBeVisible();
  expect(screen.getAllByText(/^\d{4}$/).map(tick => tick.textContent)).toEqual(["2021", "2022", "2023", "2024", "2025", "2026"]);

  const chart = screen.getByRole("img");
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(20, 0, 500, 200));
  const firstPoint = () => fireEvent(chart, new MouseEvent("pointermove", {clientX: 20, bubbles: true}));
  firstPoint();
  // The five-year anniversary was a Saturday, so the first session is Monday.
  expectCursorDate("Dec 13, 2021");
  fireEvent.keyDown(chart, {key: "ArrowRight"});
  expectCursorDate("Dec 14, 2021");
  fireEvent.click(periods.getByRole("button", {name: "2Y"}));
  expect(screen.getByText("Dec 11, 2026")).toBeVisible();
  expect(fireEvent.wheel(chart, {deltaY: -300, clientX: 20, cancelable: true})).toBe(true);
  expect(fireEvent.keyDown(chart, {key: "+", cancelable: true})).toBe(true);
  fireEvent.doubleClick(chart);
  expect(periods.getByRole("button", {name: "2Y", pressed: true})).toBeVisible();
  firstPoint();
  expectCursorDate("Dec 11, 2024");
  fireEvent.click(periods.getByRole("button", {name: "All"}));
  firstPoint();
  expectCursorDate("Dec 11, 2018");
});

it("starts long monthly CAPE history on All and keeps 10Y and 30Y selectable", () => {
  const history = Array.from({length: 146 * 12}, (_, i) => ({
    date: new Date(Date.UTC(1881, i, 1)).toISOString().slice(0, 10), value: 10 + i / 100,
  }));
  render(<MarketHistory indicator={series(history, "cape")}/>);
  const periods = within(screen.getByRole("group", {name: "Chart period"}));
  expect(periods.getAllByRole("button").map(button => button.textContent)).toEqual(["1Y", "2Y", "5Y", "10Y", "30Y", "All"]);
  expect(periods.getByRole("button", {name: "All", pressed: true})).toBeVisible();
  expect(screen.getByText("1881")).toBeVisible();
  fireEvent.click(periods.getByRole("button", {name: "30Y"}));
  expect(screen.getByText("1996")).toBeVisible();
  fireEvent.click(periods.getByRole("button", {name: "10Y"}));
  expect(screen.getByText("2016")).toBeVisible();
  expect(screen.getByText("Since 1881")).toBeVisible();
});

it("defaults shorter history to All and omits a period that would duplicate it", () => {
  const history = ["2024-12-11", "2025-12-11", "2026-12-11"].map((date, i) => ({date, value: 100 + i}));
  render(<MarketHistory indicator={series(history)}/>);
  const periods = within(screen.getByRole("group", {name: "Chart period"}));
  expect(periods.getAllByRole("button").map(button => button.textContent)).toEqual(["1Y", "All"]);
  expect(periods.getByRole("button", {name: "All", pressed: true})).toBeVisible();
});

it("ranks the selected valuation against only prior months and omits incomplete periods", () => {
  const history = Array.from({length: 361}, (_, i) => ({
    date: new Date(Date.UTC(1990, i, 1)).toISOString().slice(0,10),
    value: i < 240 ? 10 : 30,
  }));
  history[360].value = 20;
  expect(historicalRanks(history, history[360], "valuation").map(v => v.rank)).toEqual([0, 67, 67]);
  expect(historicalRanks(history, history[240], "valuation").map(v => v.rank)).toEqual([100, null, 100]);
  expect(historicalRanks(history, history[0], "valuation").map(v => v.rank)).toEqual([null, null, null]);
});

it("counts ties in the volatility denominator and excludes the selected day and all later closes", () => {
  const history = [
    {date: "2026-12-07", value: 12}, {date: "2026-12-08", value: 20},
    {date: "2026-12-09", value: 20}, {date: "2026-12-10", value: 8},
    {date: "2026-12-10", value: 20}, {date: "2026-12-11", value: 10},
  ];
  expect(historicalRanks(history, history[4], "volatility").map(item => item.rank)).toEqual([null, null, 33]);
  expect(historicalRanks(history, history[0], "volatility").map(item => item.rank)).toEqual([null, null, null]);
});

it("allows a weekend anniversary but omits incomplete or sparse volatility windows", () => {
  const history = weekdayHistory("2021-12-13", "2026-12-11");
  const current = history[history.length - 1];
  expect(historicalRanks(history, current, "volatility").map(item => item.rank)).toEqual([100, 100, 100]);
  expect(historicalRanks(history.slice(10), current, "volatility").map(item => item.rank)).toEqual([100, null, 100]);
  const sparse = history.filter((_, i) => i % 5 === 0);
  expect(historicalRanks(sparse, current, "volatility").map(item => item.rank)).toEqual([null, null, 100]);
});

it.each(["vix", "vxn"])("updates %s percentiles using history outside the visible range", id => {
  const history = weekdayHistory("2016-12-12", "2026-12-11");
  for (const point of history) {
    point.value = point.date < "2021-12-10" || point.date >= "2025-12-10" ? 10 : 30;
  }
  history[history.length - 2].value = 20;
  history[history.length - 1].value = 40;
  render(<MarketHistory indicator={series(history, id)}/>);
  const ranks = within(screen.getByRole("group", {name: "Historical volatility percentiles"}));
  const label = ranks.getByText("Volatility percentile");
  expect(label).not.toHaveAttribute("title");
  expect(label.querySelector("svg")).toBeNull();
  expect(ranks.getAllByText("100%")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", {name: "1Y"}));
  const chart = screen.getByRole("img");
  fireEvent.keyDown(chart, {key: "ArrowLeft"});
  expectCursorDate("Dec 10, 2026");
  expect(ranks.getByText("1 year").parentElement).toHaveTextContent("100%");
  expect(ranks.getByText("5 years").parentElement).toHaveTextContent("20%");
  expect(ranks.getByText("Since 2016").parentElement).toHaveTextContent("60%");
  vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(20, 0, 500, 200));
  fireEvent(chart, new MouseEvent("pointermove", {clientX: 20, bubbles: true}));
  expectCursorDate("Dec 11, 2025");
  expect(ranks.getAllByText("0%")).toHaveLength(3);
});

it.each([
  ["2026-12-23", "2026-12-22", "21:00:00Z", undefined],
  ["2026-11-27", "2026-11-25", "18:00:00Z", true],
] as const)("fills only unverified 1D sector returns from a complete closing feed on %s", async (
  session, previous_session, time, sector_at_close,
) => {
  const data = {...marketData(), intraday_enabled: true, expected_session: session,
    sectors: sectorTickers.map(ticker => ({
      ticker, name: ticker, as_of: session, month_pct: -3.5, ytd_pct: 4,
      day_pct: ticker === "XLK" ? -1.05582 : ticker === "XLF" ? null : 1,
      previous_session: ticker === "XLK" ? undefined : ticker === "XLF" ? null : previous_session,
    }))};
  const sectors = Object.fromEntries(sectorTickers.map(id => [id, id === "XLK" ? 1.25652 : 0.48869]));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, session, previous_session, bars: {}, sectors, sector_at_close,
    sector_as_of: session + "T" + time,
  })));
  render(<MarketOverview {...marketProps} data={data}/>);
  const panel = within(screen.getByRole("region", {name: "Sector performance"}));
  await panel.findByText("+1.26%");
  expect(panel.getByRole("link", {name: "View XLK on TradingView"})).toHaveAttribute("data-direction", "up");
  expect(panel.getByRole("link", {name: "View XLF on TradingView"})).toHaveTextContent("+0.49%");
  expect(panel.getByRole("link", {name: "View XLE on TradingView"})).toHaveTextContent("+1.00%");
  expect(panel.getByText("11 up")).toBeVisible();
  fireEvent.click(panel.getByRole("button", {name: "1M"}));
  expect(panel.getAllByText("-3.50%")).toHaveLength(11);
});

it("leaves a missing settled sector baseline blank while the closing auction is pending", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2026-12-23T21:01:00Z"));
  const session = "2026-12-23";
  const data = {...marketData(), intraday_enabled: true, expected_session: session,
    sectors: sectorTickers.map(ticker => ({ticker, name: ticker, as_of: session,
      day_pct: null, month_pct: 5, ytd_pct: 10}))};
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    configured: true, session, previous_session: "2026-12-22", bars: {}, sector_at_close: false,
    sectors: Object.fromEntries(sectorTickers.map(id => [id, 1])), sector_as_of: session + "T20:57:00Z",
  })));
  await act(async () => { render(<MarketOverview {...marketProps} data={data}/>); });
  expect(screen.getByRole("link", {name: "View XLK on TradingView"})).toHaveTextContent("—");
  expect(screen.getByText("Returns unavailable")).toBeVisible();
});

it("ranks sector heatmap links by the selected return and distinguishes flat from missing", () => {
  const data = marketData();
  const base = {as_of: "2026-12-11", ytd_pct: null};
  data.sectors = [
    {...base, ticker: "XLE", name: "Energy", day_pct: null, month_pct: 4.75},
    {...base, ticker: "XLK", name: "Technology", day_pct: -3.25, month_pct: 1.5},
    {...base, ticker: "XLU", name: "Utilities", day_pct: 1.25, month_pct: -2},
    {...base, ticker: "XLF", name: "Financials", day_pct: 0, month_pct: null},
  ];
  render(<MarketOverview {...marketProps} data={data}/>);
  const panel = within(screen.getByRole("region", {name: "Sector performance"}));
  const periods = within(panel.getByRole("group", {name: "Sector return period"}));
  const tile = (ticker: string) => panel.getByRole("link", {name: `View ${ticker} on TradingView`});
  expect(panel.getAllByRole("link")).toEqual(["XLU", "XLF", "XLK", "XLE"].map(tile));
  expect(tile("XLU")).toHaveTextContent("Utilities");
  expect(tile("XLU")).toHaveTextContent("XLU");
  expect(tile("XLU")).toHaveTextContent("+1.25%");
  expect(tile("XLK")).toHaveTextContent("-3.25%");
  expect(tile("XLF")).toHaveTextContent("0.00%");
  expect(tile("XLE")).toHaveTextContent("—");
  expect(panel.getByText("1 flat")).toBeVisible();

  fireEvent.click(periods.getByRole("button", {name: "1M"}));
  expect(panel.getAllByRole("link")).toEqual(["XLE", "XLK", "XLU", "XLF"].map(tile));
  expect(tile("XLE")).toHaveTextContent("+4.75%");
  expect(tile("XLF")).toHaveTextContent("—");
  expect(panel.queryByText("1 flat")).toBeNull();
});

it("keeps sector performance and its period totals without listing sector breadth", () => {
  const data: MarketSnapshot = {
    as_of: "2026-12-09", warnings: [],
    indicators: [{id: "sector_breadth", label: "Sector breadth", unit: "count", value: 7, as_of: "2026-12-09",
      change: 1, change_pct: null, history: [{date:"2026-12-08",value:6},{date:"2026-12-09",value:7}],
      source: "Sector ETF closes", source_url: "https://example.com", note: "Above 50-session average"}],
    sectors: sectorTickers.map((ticker, i) => ({ticker, name: ticker, as_of: "2026-12-09", day_pct: i-5,
      month_pct: 1, ytd_pct: -1})),
  };
  render(<MarketOverview {...marketProps} data={data}/>);
  expect(screen.queryByRole("button", {name: /sector breadth/i})).toBeNull();
  expect(screen.queryByText("Breadth")).toBeNull();
  expect(screen.queryByText("7/11")).toBeNull();
  expect(screen.getByText("5 up")).toBeVisible();
  expect(screen.getByText("1 flat")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "1M"}));
  expect(screen.getByText("11 up")).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "YTD"}));
  expect(screen.getByText("11 down")).toBeVisible();
});
