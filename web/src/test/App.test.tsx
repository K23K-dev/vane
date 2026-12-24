import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { IDBFactory } from "fake-indexeddb";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import ViewBoundary, { lazyView } from "../components/ViewBoundary";
import * as Market from "../features/market/MarketOverview";
import type { Schedule } from "../features/calendar/useCalendar";

function response(payload: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(payload),
  } as Response);
}

function installFetch(earnings?: (url: string) => Promise<Response>, releases: Schedule = {events: []}) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/api/market/summary") return response({indicators: [], sectors: [], warnings: [], as_of: "2026-12-09T21:00:00Z"});
    if (url === "/api/calendar") return response(releases);
    if (earnings && url.startsWith("/api/earnings")) return earnings(url);
    if (url === "/api/earnings") return response({
      events: Array.from({length: 7}, (_, i) => ({
        date: i < 3 ? "2098-12-31" : "2099-01-12", symbol: i === 1 ? "BRK-B" : "TEST" + i, company: "Company " + i,
        exchange: i === 0 ? "NASDAQ" : i === 1 ? "NYSE" : null,
        session: i === 0 ? "Before open" : "After close", status: i === 0 ? "Confirmed" : "Estimated",
        source_url: "https://example.com/earnings/" + i,
      })), fetched_at: new Date().toISOString(), end_date: "2099-01-28", warnings: [],
    });
    return response({ detail: "Not found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function earningsReport(symbol: string, refreshing = false) {
  return {
    fetched_at: new Date(Date.now() - (refreshing ? 8 * 60 * 60_000 : 0)).toISOString(),
    end_date: "2099-01-31", refreshing, warnings: [],
    events: [{date: "2099-01-17", symbol, company: symbol + " Corporation", session: "Before open", status: "Confirmed"}],
  };
}

describe("Vane", () => {
  const destinations = [
    "/", "/?view=macro", "/?view=cycles", "/?view=signals", "/?view=technicals",
    "/?view=backtest", "/?view=projection", "/?view=options", "/?view=calendar",
  ];

  it("opens Market without fetching Crypto or Calendar data", async () => {
    const fetchMock = installFetch();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Market overview" })).toBeVisible();
    const navigation = screen.getByRole("navigation", { name: "Primary navigation" });
    const header = navigation.closest("header")!;
    expect(header.querySelector("time")).toBeNull();
    expect(header).not.toHaveTextContent(/\b\d{1,2}:\d{2}\b/);
    const nav = within(navigation);
    expect(nav.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual(destinations);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/market/summary"]);
    const selector = within(screen.getByRole("group", {name: "Market view"}));
    expect(selector.getByRole("button", {name: "Stocks", pressed: true})).toBeVisible();
    expect(selector.getByRole("button", {name: "Crypto", pressed: false})).toBeVisible();
    expect(screen.queryByRole("region", {name: "Crypto indicators"})).toBeNull();
  });

  it("keeps every destination accessible after collapsing the sidebar and reloading", async () => {
    installFetch();
    const user = userEvent.setup();
    const page = render(<App/>);
    await user.click(screen.getByRole("button", {name: "Collapse navigation"}));
    expect(localStorage.getItem("disclosed.compact-nav")).toBe("true");
    page.unmount();
    render(<App/>);
    const nav = within(screen.getByRole("navigation", {name: "Primary navigation"}));
    expect(nav.getAllByRole("link")).toHaveLength(destinations.length);
    await user.click(nav.getByRole("link", {name: "Calendar"}));
    expect(await screen.findByRole("heading", {name: "Calendar"})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Expand navigation"}));
    expect(nav.getByRole("link", {name: "Calendar", current: "page"})).toBeVisible();
  });

  it("keeps mobile navigation closed until requested and dismisses it on page selection", async () => {
    installFetch();
    vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
    const user = userEvent.setup();
    render(<App/>);
    const menu = screen.getByRole("button", {name: "Open navigation"});
    const drawer = screen.getByRole("dialog", {hidden: true}) as HTMLDialogElement;
    // jsdom implements the open attribute but not the native dialog methods.
    Object.assign(drawer, {
      showModal() { drawer.open = true; },
      close() { drawer.open = false; },
    });
    expect(screen.queryByRole("navigation")).toBeNull();
    await user.click(menu);
    const nav = within(screen.getByRole("navigation", {name: "Primary navigation"}));
    expect(nav.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual(destinations);
    await user.click(nav.getByRole("link", {name: "Market", current: "page"}));
    expect(drawer.open).toBe(false);
    await user.click(menu);
    await user.click(nav.getByRole("link", {name: "Calendar"}));
    expect(drawer.open).toBe(false);
    expect(await screen.findByRole("heading", {name: "Calendar"})).toBeVisible();
    await user.click(menu);
    expect(nav.getByRole("link", {name: "Calendar", current: "page"})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Close navigation"}));
    expect(drawer.open).toBe(false);
  });

  function chart(ticker: string, closes: number[]) {
    const closed = Date.now() >= Date.parse("2025-03-14T20:15:00Z");
    return response({
      ticker, company_name: ticker + " Fund",
      completed_session: closed ? "2025-03-14" : "2025-03-13",
      refresh_at: closed ? "2025-03-17T20:15:00Z" : "2025-03-14T20:15:00Z",
      prices: closes.map((close, i) => ({
        date: new Date(Date.UTC(2025, 2, 15 - closes.length + i)).toISOString().slice(0, 10),
        open: close, close, low: close - 1, high: close + 1, volume: 1000,
      })),
    });
  }

  it("filters triangle results and keeps a downside break distinct from a failed setup", async () => {
    window.history.replaceState({}, "", "/?view=technicals&symbol=QQQ");
    const user = userEvent.setup();
    const closes = [100,102,105,108,110,108,105,102,100,97,95,93,90,92,94,96,98,100,102,104,
      106,104,103,101,100,99,97,96,94,95,97,99,90];
    vi.stubGlobal("fetch", () => chart("QQQ", closes));
    render(<App/>);
    await user.click(await screen.findByRole("combobox", {name: "Filter patterns"}));
    await user.click(screen.getByRole("option", {name: "Symmetrical triangle"}));
    await user.click(screen.getByRole("button", {name: /Symmetrical triangle Breakout ↓/}));
    expect(screen.getByRole("button", {name: "Upper boundary"})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Lower boundary"}));
    expect(screen.getByText("94.00", {selector: ".ta-price-tag"})).toBeVisible();
    expect(screen.queryByRole("button", {name: "Invalidation"})).toBeNull();
  });

  it("opens a historical setup, switches tickers by name and excludes unfinished daily bars", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2025-03-14T19:55:00Z")); // 3:55 p.m. Eastern
    window.history.replaceState({}, "", "/?view=technicals&symbol=qqq");
    const user = userEvent.setup();
    const flag = [100,104,108,112,116,120,118,117,115,116,122];
    const fetchMock = vi.fn((url: string) => url === "/api/chart/QQQ?range=5y" ? chart("QQQ", [...flag, 125, 125])
      : url === "/api/chart/AAPL?range=5y" ? chart("AAPL", flag) : response({}, 404));
    vi.stubGlobal("fetch", fetchMock);
    render(<App/>);
    await user.click(await screen.findByRole("button", {name: /Bull flag Breakout/}));
    expect(screen.getByText("$121.00")).toBeVisible();
    expect(screen.getByText("$112.00")).toBeVisible();
    const guide = screen.getByRole("button", {name: "Breakout level", pressed: false});
    await user.click(guide);
    expect(screen.getByText("121.00", {selector: ".ta-price-tag"})).toBeInTheDocument();
    await user.click(screen.getByRole("button", {name: "Invalidation"}));
    expect(screen.getByText("112.00", {selector: ".ta-price-tag"})).toBeInTheDocument();
    expect(guide).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("img", {name: /QQQ daily candlesticks with Bull flag/})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Latest chart"}));
    await user.click(screen.getByRole("button", {name: "3M"}));
    expect(screen.getByRole("button", {name: "3M", pressed: true})).toBeVisible();
    const ticker = screen.getByRole("combobox", {name: "Stock or ETF ticker"});
    await user.clear(ticker);
    await user.type(ticker, "Apple");
    const firstMatch = screen.getAllByRole("option")[0];
    expect(firstMatch).toHaveAccessibleName("AAPL Apple");
    await user.click(firstMatch);
    const forming = await screen.findByRole("button", {name: /Bull flag Forming/, pressed: true});
    expect(screen.getByRole("img", {name: /AAPL daily candlesticks with Bull flag/})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Trendlines"}));
    expect(screen.getByRole("img", {name: /AAPL daily candlesticks with trendlines/})).toBeVisible();
    await user.click(forming);
    expect(forming).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", {name: /Bull flag Breakout/})).toBeNull();
    expect(window.location.search).toBe("?view=technicals&symbol=AAPL");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    vi.setSystemTime(new Date("2025-03-14T20:15:00Z"));
    act(() => { window.dispatchEvent(new Event("focus")); });
    expect(await screen.findByRole("button", {name: /Bull flag Breakout/})).toBeVisible();
    expect(screen.queryByRole("button", {name: /Bull flag Forming/})).toBeNull();
  });

  it("offers a local retry after a render failure and keeps navigation usable", async () => {
    const fetchMock = installFetch();
    const user = userEvent.setup();
    const crash = vi.spyOn(Market, "default").mockImplementation(() => { throw new Error("Unexpected render error"); });
    render(<App/>, {onCaughtError: vi.fn()});
    expect(screen.getByRole("alert")).toHaveTextContent("This tab ran into a problem");
    const nav = within(screen.getByRole("navigation", {name:"Primary navigation"}));
    expect(nav.getAllByRole("link")).toHaveLength(destinations.length);
    await user.click(nav.getByRole("link", {name:"Calendar"}));
    expect(await screen.findByRole("heading", {name:"Calendar"})).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    await user.click(nav.getByRole("link", {name:"Market"}));
    crash.mockRestore();
    await user.click(screen.getByRole("button", {name:"Try again"}));
    expect(screen.getByRole("heading", {name:"Market overview"})).toBeVisible();
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/market/summary")).toHaveLength(1);
  });

  it("offers to reload on a failed lazy import without looping", async () => {
    const load = vi.fn(async () => { throw new Error("Missing chunk"); });
    const Broken = lazyView(load);
    render(<ViewBoundary label="Calendar"><Broken/></ViewBoundary>, {onCaughtError: vi.fn()});
    expect(await screen.findByRole("button", {name:"Reload Vane"})).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("This tab couldn’t load");
    expect(load).toHaveBeenCalledTimes(1);
  });

  it.each(["/#crypto", "/?view=crypto", "/?asset=btc"])("opens bookmark %s on Market even if both Crypto feeds fail", async url => {
    window.history.replaceState({}, "", url);
    const fetchMock = installFetch();
    render(<App/>);
    expect(await screen.findByText("Data unavailable. Refresh to retry.")).toBeVisible();
    expect(screen.getByRole("link", {name: "Market", current: "page"})).toBeVisible();
    expect(screen.getByRole("heading", {name: "Market overview"})).toBeVisible();
    expect(screen.getByRole("button", {name: "Crypto", pressed: true})).toBeVisible();
    expect(screen.queryByRole("region", {name: "Market indicators"})).toBeNull();
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/?asset=btc");
    expect(fetchMock.mock.calls.map(([path]) => path).sort()).toEqual([
      "/api/crypto/btc", "/api/crypto/crypto_fear_greed",
    ]);
  });

  it("refreshes only the selected market view, reuses fresh quotes and stops polling hidden feeds", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
    const btc = {id: "btc", label: "Bitcoin · BTC/USD", unit: "usd", value: 90, as_of: "2026-12-12",
      change: -10, change_pct: -10, source: "Kraken", source_url: "https://www.kraken.com", note: null,
      history: [
        {date: "2026-12-11", open: 95, high: 110, low: 90, value: 100},
        {date: "2026-12-12", open: 100, high: 105, low: 85, value: 90},
      ]};
    const fear = {id: "crypto_fear_greed", label: "Crypto Fear & Greed", unit: "index", value: 30,
      rating: "fear", as_of: btc.as_of, history: [{date: btc.as_of, value: 30, rating: "fear"}]};
    const load = vi.fn((url: string) => {
      if (url === "/api/crypto/btc") return response({series: btc, high_all: 110});
      if (url === "/api/crypto/crypto_fear_greed") return response({series: fear});
      if (url === "/api/crypto/btc/history") return response(btc);
      if (url === "/api/market/summary") return response({indicators: [], sectors: [], warnings: [], as_of: btc.as_of});
      return response({detail: "Unexpected route"}, 404);
    });
    vi.stubGlobal("fetch", load);
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/?asset=btc");
    render(<App/>);
    const chart = {name: "Bitcoin · BTC/USD history"};
    expect(await screen.findByRole("region", chart)).toBeVisible();
    expect(load.mock.calls.map(([url]) => url).sort()).toEqual([
      "/api/crypto/btc", "/api/crypto/btc/history", "/api/crypto/crypto_fear_greed",
    ]);
    load.mockClear();
    await user.click(screen.getByRole("button", {name: "Refresh market data"}));
    expect(load.mock.calls.map(([url]) => url).sort()).toEqual([
      "/api/crypto/btc", "/api/crypto/crypto_fear_greed",
    ]);
    load.mockClear();
    const nav = within(screen.getByRole("navigation", {name: "Primary navigation"}));
    await user.click(nav.getByRole("link", {name: "Market"}));
    expect(window.location.search).toBe("");
    expect(screen.getByRole("button", {name: "Stocks", pressed: true})).toBeVisible();
    expect(screen.queryByRole("region", chart)).toBeNull();
    expect(load.mock.calls.map(([url]) => url)).toEqual(["/api/market/summary"]);
    load.mockClear();
    await user.click(screen.getByRole("button", {name: "Crypto", pressed: false}));
    expect(window.location.search).toBe("?asset=btc");
    expect(screen.getByRole("region", chart)).toBeVisible();
    expect(load).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", {name: "Stocks", pressed: false}));
    expect(window.location.search).toBe("");
    expect(load).not.toHaveBeenCalled();
    vi.setSystemTime(Date.now() + 5 * 60_000);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(load.mock.calls.map(([url]) => url)).toEqual(["/api/market/summary"]);
  });

  it("opens a fresh hosted chart before the summary and keeps it mounted as daily ranges arrive", async () => {
    vi.stubEnv("VITE_HOSTED_RESEARCH", "1");
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-11T15:00:00Z"));
    let finishSummary!: (value: Response) => void, finishHistory!: (value: Response) => void;
    const summary = new Promise<Response>(resolve => { finishSummary = resolve; });
    const history = new Promise<Response>(resolve => { finishHistory = resolve; });
    const bar = {date: "2026-12-11T14:30:00Z", open: 100, high: 106, low: 99, value: 105};
    const session = {configured: true, source: "Yahoo Finance", session: "2026-12-11", previous_session: "2026-12-10"};
    let send!: (frame: object) => void;
    const quotes = new ReadableStream({start(controller) {
      send = frame => controller.enqueue(new TextEncoder().encode("data: " + JSON.stringify({...session, ...frame}) + "\n\n"));
      send({previous_closes: {spy: 100}, bars: {spy: [bar]}});
    }});
    const load = vi.fn((url: string) => {
      if (url === "/api/market/summary") return summary;
      if (url === "/api/market/history/spy") return history;
      return new Response(quotes, {headers: {"Content-Type": "text/event-stream; charset=utf-8"}});
    });
    vi.stubGlobal("fetch", load);
    await act(async () => { render(<App/>); });
    const chart = screen.getByRole("region", {name: "S&P 500 · SPY history"});
    const plot = within(chart).getByRole("img");
    expect(chart).toHaveTextContent("$105.00+5.00%");
    expect(within(chart).queryByText("All")).toBeNull();
    expect(screen.getByRole("button", {name: "View Nasdaq-100 history"})).not.toHaveTextContent("$105.00");
    await act(async () => { send({bars: {qqq: [bar]}}); send({done: true, warning: null}); });
    expect(within(chart).getByRole("img")).toBe(plot);
    expect(screen.getByRole("button", {name: "View Nasdaq-100 history"})).toHaveTextContent("$105.00");
    expect(screen.getByRole("button", {name: "View Nasdaq-100 history"})).not.toHaveTextContent("%");
    expect(screen.getByRole("button", {name: /SPY drawdown/})).toBeDisabled();
    expect(load).toHaveBeenCalledTimes(2);
    expect(localStorage.getItem("vane.market-spy.v1")).toBeNull();
    expect(localStorage.getItem("disclosed.market-summary.v1")).toBeNull();

    const spy = {id: "spy", label: "S&P 500 · SPY", unit: "usd", as_of: "2026-12-10", value: 101,
      history: [{date: "2026-12-10", value: 101}]};
    await act(async () => { finishSummary(Response.json({as_of: "2026-12-10T23:00:00Z", partial_history: ["spy"],
      indicators: [spy], sectors: [], warnings: [], intraday_enabled: true})); });
    expect(load).toHaveBeenCalledTimes(2);
    expect(chart).toHaveTextContent("$105.00+3.96%");
    expect(within(chart).getByRole("img")).toBe(plot);
    await act(async () => { fireEvent.click(within(chart).getByText("All")); });
    expect(load.mock.calls.at(-1)?.[0]).toBe("/api/market/history/spy");
    fireEvent.click(within(chart).getByText("1D"));
    await act(async () => { finishHistory(Response.json(spy)); });
    expect(within(chart).getByRole("img")).toBe(plot);
    expect(within(chart).getByText("1D")).toHaveAttribute("aria-pressed", "true");
    expect(within(chart).getByText("All")).toBeVisible();
    expect(load).toHaveBeenCalledTimes(3);
    expect(localStorage.getItem("vane.market-spy.v1")).toBeNull();
  });

  it("starts hosted prices alongside the summary, then uses the verified close without a second fetch", async () => {
    vi.stubEnv("VITE_HOSTED_RESEARCH", "1");
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-11T15:00:00Z"));
    const spy = {id: "spy", label: "SPY", unit: "usd", as_of: "2026-12-10", value: 100,
      change: 0, change_pct: 0, history: [{date: "2026-12-10", value: 100}]};
    const saved = {as_of: "2026-12-10T23:00:00Z", partial_history: [], indicators: [spy],
      sectors: [], warnings: [], intraday_enabled: true};
    localStorage.setItem("disclosed.market-summary.v1", JSON.stringify(saved));
    let finish!: (value: Response) => void;
    const summary = new Promise<Response>(resolve => { finish = resolve; });
    const bar = {date: "2026-12-11T14:30:00Z", open: 100, high: 106, low: 99, value: 105};
    const load = vi.fn((path: string) => path === "/api/market/summary" ? summary :
      response({configured: true, session: "2026-12-11", bars: {spy: [bar], qqq: []}, sectors: {}}));
    vi.stubGlobal("fetch", load);
    await act(async () => { render(<App/>); });
    expect(load.mock.calls.map(([path]) => path).sort()).toEqual(["/api/market/intraday?stream=1", "/api/market/summary"]);
    const chart = screen.getByRole("region", {name: "SPY history"});
    expect(chart).toHaveTextContent("$100.00");
    expect(chart).not.toHaveTextContent("$105.00");
    await act(async () => { finish(Response.json(saved)); });
    expect(chart).toHaveTextContent("$105.00");
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("opens Market on SPY, reuses it for drawdowns and loads Shiller P/E only on selection", async () => {
    // Start on Monday and skip weekends, as the ETF source does.
    const history = Array.from({length: 500}, (_, i) => ({
      date: new Date(Date.UTC(2024, 0, 1 + i + 2 * Math.floor(i / 5))).toISOString().slice(0, 10), value: 110 + i / 10,
      open: 110 + i / 10, high: 111 + i / 10, low: 109 + i / 10,
    }));
    history[0] = {...history[0], value: 200, high: 202};
    const spy = { id: "spy", label: "SPY", unit: "usd", history, value: history.at(-1)!.value, as_of: history.at(-1)!.date,
      change: 1, change_pct: 1, source: "Test", source_url: "https://example.com", note: null };
    const cape = { ...spy, id: "cape", label: "CAPE", unit: "multiple",
      history: history.map(({date, value}) => ({date, value})) };
    const brief = { as_of: "2026-06-01T21:00:00Z", warnings: [], sectors: [], partial_history: ["spy", "cape"],
      prior_highs: {spy: cape.history[0]},
      indicators: [{...spy, history: cape.history.slice(-63)}, {...cape, history: cape.history.slice(-28)}] };
    const load = vi.fn((url: string) => {
      if (url === "/api/market/summary") return response(brief);
      if (url === "/api/market/history/cape") return response(cape);
      if (url === "/api/market/history/spy") return response(spy);
      return response({detail: "Unexpected route"}, 404);
    });
    vi.stubGlobal("fetch", load);
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/?view=options");
    render(<App/>);
    const nav = within(screen.getByRole("navigation", {name: "Primary navigation"}));
    const requested = () => load.mock.calls.map(([path]) => path).filter(s => s.startsWith("/api/market"));
    expect(requested()).toEqual(["/api/market/summary"]);
    await user.click(nav.getByRole("link", {name: "Market"}));
    expect(await screen.findByRole("button", {name: "Candlestick chart"})).toBeVisible();
    expect(screen.getByRole("button", {name: "View S&P 500 history", pressed: true})).toBeVisible();
    expect(requested()).toEqual(["/api/market/summary", "/api/market/history/spy"]);
    const drawdown = screen.getByRole("button", {name: /SPY drawdown/});
    expect(drawdown).toHaveTextContent("-20.05%ATH $200.00");
    await user.click(drawdown);
    expect(screen.getByLabelText("Drawdown details")).toHaveTextContent("All-time high$200.00High dateJan 1, 2024");
    await user.click(screen.getByRole("button", {name: "View Shiller P/E history"}));
    expect(await screen.findByRole("img", {name: /CAPE history/})).toBeVisible();
    await user.click(nav.getByRole("link", {name: "Options"}));
    await user.click(nav.getByRole("link", {name: "Market"}));
    expect(screen.getByRole("img", {name: /SPY history/})).toBeVisible();
    expect(requested()).toEqual(["/api/market/summary", "/api/market/history/spy", "/api/market/history/cape"]);
  });

  it("restores a recent overview and chart while refreshing, and discards expired data", async () => {
    vi.stubGlobal("indexedDB", new IDBFactory());
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-11T21:00:00Z"));
    const spy = { id: "spy", label: "SPY", unit: "usd", value: 601, change: 1, change_pct: 0.17,
      as_of: "2026-12-11", history: [
        {date: "2026-12-10", open: 598, high: 601, low: 597, value: 600},
        {date: "2026-12-11", open: 600, high: 602, low: 599, value: 601},
      ] };
    const saved = { as_of: new Date().toISOString(), partial_history: ["spy"], warnings: [],
      indicators: [{...spy, history: spy.history.slice(-1)}],
      sectors: [{ticker: "XLK", name: "Technology", day_pct: 1, month_pct: 2, ytd_pct: 3}] };
    const market = vi.fn().mockResolvedValueOnce(await response(saved)).mockReturnValue(new Promise(() => {}));
    const history = vi.fn(() => response(spy));
    vi.stubGlobal("fetch", (url: string) => {
      if (url === "/api/market/summary") return market();
      if (url === "/api/market/history/spy") return history();
      return response({events: []});
    });
    const initial = render(<App/>);
    await screen.findByRole("img", {name: /SPY history/});
    initial.unmount();
    const next = render(<App/>);
    expect(screen.getByText("+1.00%")).toBeVisible();
    expect(screen.getByText("Saved overview")).toBeVisible();
    expect(screen.queryByText("Loading market history…")).toBeNull();
    expect(screen.getByRole("region", {name: "Market indicators"})).toHaveAttribute("aria-busy", "false");
    expect(await screen.findByRole("img", {name: /SPY history/})).toBeVisible();
    expect(history).toHaveBeenCalledTimes(1);
    expect(market).toHaveBeenCalledTimes(2);
    next.unmount();
    vi.setSystemTime(new Date("2026-12-12T21:01:00Z"));
    render(<App/>);
    expect(screen.getByText("Loading market history…")).toBeVisible();
    expect(screen.getByRole("region", {name: "Market indicators"})).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText(/unavailable/i)).toBeNull();
    expect(screen.queryByText("+1.00%")).toBeNull();
    expect(screen.queryByRole("img", {name: /SPY history/})).toBeNull();
  });

  it("opens old put links and switches to a shareable covered call view", async () => {
    const user = userEvent.setup();
    const fetchMock = installFetch();
    window.history.replaceState({}, "", "/?view=puts");
    const first = render(<App/>);
    expect(await screen.findByRole("button", { name: "Cash-secured put", pressed: true })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith("/api/puts/QQQ", expect.anything());
    await user.click(screen.getByRole("button", { name: "Covered call" }));
    expect(window.location.search).toBe("?view=options&strategy=covered-call");
    expect(fetchMock).toHaveBeenCalledWith("/api/calls/QQQ", expect.anything());
    first.unmount();
    render(<App/>);
    expect(await screen.findByRole("button", { name: "Covered call", pressed: true })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Cash-secured put" }));
    expect(window.location.search).toBe("?view=options");
  });

  it("withholds a prior-session volatility reading in Options until the next close arrives", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-16T20:59:00Z"));
    window.history.replaceState({}, "", "/?view=options&symbol=QQQ");
    const vxn = {id: "vxn", as_of: "2026-12-15", value: 23.5, history: []};
    const data = {as_of: "2026-12-15", expected_session: "2026-12-15", indicators: [vxn], sectors: [], warnings: []};
    vi.stubGlobal("fetch", (url: string) => url === "/api/market/summary" ? response(data) : response({}, 503));
    render(<App/>);
    expect(await screen.findByText("23.50")).toBeVisible();
    data.expected_session = "2026-12-16";
    vi.setSystemTime(new Date("2026-12-16T21:05:00Z"));
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(screen.queryByText("23.50")).toBeNull();
    vxn.as_of = data.as_of = data.expected_session;
    vxn.value = 26.25;
    vi.setSystemTime(new Date("2026-12-16T21:25:00Z"));
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(await screen.findByText("26.25")).toBeVisible();
  });

  it("hides the last Options volatility reading when the post-close summary fails", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-16T20:59:00Z"));
    window.history.replaceState({}, "", "/?view=options&symbol=QQQ");
    const summary = (day: string, value: number) => response({
      as_of: day, expected_session: day, sectors: [], warnings: [],
      indicators: [{id: "vxn", as_of: day, value, history: []}],
    });
    const load = vi.fn()
      .mockImplementationOnce(() => summary("2026-12-15", 23.5))
      .mockImplementationOnce(() => response({}, 404))
      .mockImplementationOnce(() => summary("2026-12-16", 26.25));
    vi.stubGlobal("fetch", (url: string) => url === "/api/market/summary" ? load() : response({}, 404));
    render(<App/>);
    expect(await screen.findByText("23.50")).toBeVisible();
    vi.setSystemTime(new Date("2026-12-16T21:15:00Z"));
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(screen.queryByText("23.50")).toBeNull();
    vi.setSystemTime(new Date("2026-12-16T21:20:00Z"));
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(await screen.findByText("26.25")).toBeVisible();
  });

  it("shows useful market errors for both JSON and non-JSON responses", async () => {
    const user = userEvent.setup();
    const market = vi.fn()
      .mockImplementationOnce(() => response({ detail: "Source unavailable" }, 502))
      .mockResolvedValue({ok: false, status: 503, json: async () => { throw new SyntaxError(); }});
    vi.stubGlobal("fetch", (url: string) => url === "/api/market/summary" ? market() : response({events: [], warnings: []}));
    render(<App/>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Source unavailable");
    await user.click(screen.getByRole("button", {name: "Refresh market data"}));
    expect(await screen.findByRole("alert")).toHaveTextContent("Request failed (503)");
  });

  it("preserves the last market summary on failed or malformed refreshes until recovery", async () => {
    const user = userEvent.setup();
    const summary = (as_of: string, day_pct: number) => ({
      as_of, indicators: [], partial_history: [], warnings: [],
      sectors: [{ticker: "XLK", name: "Technology", day_pct, month_pct: 2, ytd_pct: 3}],
    });
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(await response(summary("2026-12-08", 1)))
      .mockResolvedValueOnce(await response({detail: "Data unavailable"}, 404))
      .mockResolvedValueOnce(await response({indicators: null}))
      .mockResolvedValueOnce(await response({...summary("2026-12-09", 0), sectors: []}))
      .mockResolvedValueOnce(await response(summary("2026-12-09", 2))));
    render(<App/>);
    expect(await screen.findByText("+1.00%")).toBeVisible();
    const refresh = screen.getByRole("button", {name:"Refresh market data"});
    for (const error of ["Data unavailable", "Invalid market summary", "No market data returned"]) {
      await user.click(refresh);
      expect(await screen.findByRole("alert")).toHaveTextContent("Showing earlier data. " + error);
      expect(screen.getByText("+1.00%")).toBeVisible();
    }
    await user.click(refresh);
    expect(await screen.findByText("+2.00%")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("opens Calendar on demand and selects reports across the new year", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2098-12-30T15:00:00Z"));
    window.history.replaceState({}, "", "/");
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);
    const nav = within(screen.getByRole("navigation", { name: "Primary navigation" }));
    const calendar = nav.getByRole("link", { name: "Calendar" });
    expect(calendar).toHaveAttribute("href", "/?view=calendar");
    const requests = () => fetchMock.mock.calls.map(([url]) => url).filter(url => url !== "/api/market/summary").sort();
    expect(requests()).toEqual([]);

    await user.click(calendar);
    expect(window.location.search).toBe("?view=calendar");
    expect(calendar).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Calendar", level: 1 })).toBeVisible();
    const main = within(screen.getByRole("main"));
    expect(main.getByRole("button", { name: "All events", pressed: true })).toBeVisible();
    const first = await main.findByRole("link", { name: /TEST0/ });
    expect(first).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=NASDAQ%3ATEST0");
    expect(first).toHaveAttribute("target", "_blank");
    const december = within(main.getByRole("table", { name: "December 2098 calendar" }));
    expect(december.getAllByRole("columnheader")).toHaveLength(7);
    expect(december.getByRole("button", { name: /December 31, 2098, 3 reports/i })).toHaveAttribute("aria-pressed", "true");
    expect(december.getByRole("button", { name: /December 29, 2098/i })).toBeDisabled();
    expect(main.getByRole("button", { name: "Previous month" })).toBeDisabled();
    const dayDetails = within(main.getByRole("region", { name: /December 31, 2098/ }));
    expect(dayDetails.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual(
      ["NASDAQ%3ATEST0", "NYSE%3ABRK.B", "TEST2"]
        .map(symbol => "https://www.tradingview.com/chart/?symbol=" + symbol),
    );
    expect(first).toHaveTextContent("Confirmed");
    expect(first).toHaveTextContent("Before open");
    expect(dayDetails.getByRole("link", { name: /BRK-B/ })).toHaveTextContent("After close");
    expect(dayDetails.getByRole("link", { name: /BRK-B/ })).toHaveTextContent("Estimated");
    expect(within(main.getByRole("region", { name: /January 12, 2099/ })).getAllByRole("link")).toHaveLength(4);

    await user.click(main.getByRole("button", { name: "Next month" }));
    const january = within(main.getByRole("table", { name: "January 2099 calendar" }));
    expect(main.getByRole("button", { name: "Next month" })).toBeDisabled();
    expect(january.getByRole("button", { name: /January 29, 2099/i })).toBeDisabled();
    await user.click(january.getByRole("button", { name: /January 12, 2099, 4 reports/i }));
    const januaryReports = within(main.getByRole("region", { name: /January 12, 2099/ }));
    expect(januaryReports.getAllByRole("link")).toHaveLength(4);
    expect(januaryReports.getByRole("link", { name: /Company 6/ })).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=TEST6");
    expect(main.queryByRole("link", { name: /TEST0/ })).not.toBeInTheDocument();
    await user.click(main.getByRole("button", { name: "Today" }));
    expect(main.getByRole("table", { name: "December 2098 calendar" })).toBeVisible();
    expect(main.getByRole("button", { name: /December 30, 2098, 0 events/i })).toHaveAttribute("aria-pressed", "true");
    expect(main.getAllByRole("link")).toHaveLength(7);
    await user.click(main.getByRole("button", { name: /December 31, 2098, 3 reports/i }));
    await user.keyboard("{ArrowRight}");
    expect(main.getByRole("button", { name: /January 1, 2099, 0 events/i })).toHaveAttribute("aria-pressed", "true");
    expect(main.queryByRole("region", { name: /December 31, 2098/ })).not.toBeInTheDocument();
    expect(main.getAllByRole("link")).toHaveLength(4);
    expect(requests()).toEqual(["/api/calendar", "/api/earnings"]);

    await user.click(nav.getByRole("link", { name: "Market" }));
    vi.setSystemTime(Date.now() + 5 * 60_000);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(requests()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it.each(["/?view=earnings", "/#earnings", "/#calendar"])("opens the combined calendar from bookmark %s", async url => {
    window.history.replaceState({}, "", url);
    const fetchMock = installFetch();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Calendar", level: 1 })).toBeVisible();
    expect(await screen.findByRole("link", { name: /TEST0/ })).toBeVisible();
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/?view=calendar");
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it("sorts day shortcuts and reports by market cap and keeps a matching date when filtering", async () => {
    window.history.replaceState({}, "", "/?view=calendar");
    const calendar = earningsReport("ONE");
    const report = calendar.events[0];
    const events = [
      { ...report, date: "2099-01-16", symbol: "EARLY", is_sp500: true },
      { ...report, symbol: "SMALL", market_cap: 1e9, is_sp500: false, is_nasdaq100: true },
      { ...report, symbol: "UNKNOWN", market_cap: null, is_sp500: null, is_nasdaq100: false },
      { ...report, symbol: "LARGE", market_cap: 500e9, is_sp500: true, is_nasdaq100: true,
        expected_eps: -0.5, implied_move_pct: 5.72 },
      { ...report, symbol: "MEDIUM", market_cap: 60e9, is_sp500: true, is_nasdaq100: false,
        expected_eps: 0, implied_move_pct: null },
    ];
    const fetchMock = installFetch(() => response({ ...calendar, events }));
    const user = userEvent.setup();
    render(<App/>);
    await user.click(await screen.findByRole("button", {name: "Earnings"}));
    const date = await screen.findByRole("button", {name: /January 17, 2099, 4 reports/});
    expect(date.querySelector("img")).toBeNull();
    expect(date).not.toHaveTextContent("LARGE");
    const shortcut = screen.getByRole("button", {name: /^Show events from .*January 17, 2099: LARGE, MEDIUM, SMALL$/});
    expect(Array.from(shortcut.querySelectorAll("img"), img => img.getAttribute("src"))).toEqual(
      ["LARGE", "MEDIUM", "SMALL"].map(symbol => "https://logoapi.sh/icon/ticker/" + symbol + ".svg"),
    );
    expect(screen.getByRole("region", {name: /January 16, 2099/})).toBeVisible();
    await user.click(shortcut);
    expect(date).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("region", {name: /January 16, 2099/})).not.toBeInTheDocument();
    const links = () => within(screen.getByRole("region", {name: /January 17, 2099/})).getAllByRole("link");
    expect(links().map(row => row.querySelector("strong")?.textContent)).toEqual(["LARGE","MEDIUM","SMALL","UNKNOWN"]);
    expect(links()[0]).toHaveTextContent(/\$500B.*-\$0\.50.*±5\.72%/);
    expect(links()[1]).toHaveTextContent(/\$0\.00.*Implied move—/);
    await user.click(screen.getByRole("button", {name: "S&P 500"}));
    expect(screen.getByText(/Index membership unavailable for 1 report/)).toBeVisible();
    expect(screen.getByRole("button", {name: /^Show events from .*January 17, 2099: LARGE, MEDIUM$/})).toBeVisible();
    expect(links().map(row => row.querySelector("strong")?.textContent)).toEqual(["LARGE","MEDIUM"]);
    await user.click(screen.getByRole("button", {name: "Nasdaq-100"}));
    expect(links().map(row => row.querySelector("strong")?.textContent)).toEqual(["LARGE","SMALL"]);
    expect(screen.getByRole("button", {name: /January 17, 2099, 2 reports/})).toHaveAttribute("aria-pressed","true");
    await user.click(screen.getByRole("button", {name: "All"}));
    expect(links()).toHaveLength(4);
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it("searches all dates within the active index, jumps to the earliest match and clears without a refetch", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2098-12-30T15:00:00Z"));
    window.history.replaceState({}, "", "/?view=calendar");
    const events = [
      { date: "2098-12-31", symbol: "DEC", company: "December Capital", is_sp500: true },
      { date: "2099-01-04", symbol: "OUT", company: "Micro Devices", is_sp500: false },
      { date: "2099-01-08", symbol: "SYS", company: "Micro Systems", is_sp500: true },
      { date: "2099-01-17", symbol: "MSFT", company: "Microsoft Corporation", is_sp500: true },
    ];
    const fetchMock = installFetch(() => response({end_date: "2099-01-28", warnings: [], events}));
    const user = userEvent.setup();
    render(<App/>);
    await user.click(await screen.findByRole("button", {name: "Earnings"}));
    const main = within(screen.getByRole("main"));
    expect(await main.findByRole("link", {name: /December Capital/})).toBeVisible();
    const search = main.getByRole("searchbox", {name: "Search ticker or company"});
    await user.click(main.getByRole("button", {name: "S&P 500"}));
    await user.type(search, "iCrO");
    expect(main.getByRole("button", {name: /January 8, 2099, 1 report/})).toHaveAttribute("aria-pressed", "true");
    expect(main.getAllByRole("link")).toHaveLength(2);
    expect(main.getByRole("link", {name: /Micro Systems/})).toBeVisible();
    expect(main.getByRole("link", {name: /Microsoft Corporation/})).toBeVisible();
    await user.clear(search);
    expect(main.getByRole("button", {name: /December 31, 2098, 1 report/})).toHaveAttribute("aria-pressed", "true");
    expect(main.getAllByRole("link")).toHaveLength(3);
    await user.type(search, "sF");
    expect(main.getByRole("link")).toHaveTextContent("MSFT");
    expect(main.getByRole("button", {name: /January 17, 2099, 1 report/})).toHaveAttribute("aria-pressed", "true");
    await user.type(search, "x");
    expect(main.getByText("No matching companies.")).toBeVisible();
    expect(main.queryByRole("link")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it("excludes premarket reports at the Eastern open when switching indexes", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-07-13T13:30:00Z"));
    window.history.replaceState({}, "", "/?view=calendar");
    const report = { ...earningsReport("EARLY").events[0], date: "2026-07-13", is_sp500: true };
    installFetch(() => response({end_date: "2026-07-31", warnings: [], events: [
      report,
      {...report, symbol: "LATE", session: "After close", is_sp500: false},
      {...report, symbol: "NEXT", date: "2026-07-14"},
    ]}));
    const user = userEvent.setup();
    render(<App/>);
    await user.click(await screen.findByRole("button", {name: "Earnings"}));
    expect(await screen.findByRole("link", {name: /LATE/})).toBeVisible();
    expect(screen.queryByText("EARLY")).toBeNull();
    await user.click(screen.getByRole("button", {name: "S&P 500"}));
    expect(screen.getByRole("button", {name: /July 14, 2026, 1 report/})).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", {name: "All"}));
    expect(screen.getByRole("button", {name: /July 13, 2026, 1 report/})).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("link", {name: /LATE/})).toBeVisible();
  });

  it("filters upcoming economic releases with ET times and handles partial data", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2026-12-15T13:31:00Z"));
    window.history.replaceState({}, "", "/?view=calendar");
    const user = userEvent.setup();
    const events = ["Past report","Retail sales","Initial jobless claims","GDP","PCE inflation","Employment Situation","Consumer Price Index","FOMC policy decision"]
      .map((title, i) => ({title, date: "2026-12-" + (15 + i), time_et: i === 7 ? null : "08:30", source_url: "https://example.com/" + i}));
    const fetchMock = installFetch(() => response({events: [], warnings: [], end_date: "2026-12-31"}),
      {events, unavailable_sources: ["BLS"]});
    render(<App/>);
    await user.click(await screen.findByRole("button", {name: "Economic"}));
    const agenda = within(screen.getByRole("main"));
    expect(await agenda.findByText("Some release dates could not be refreshed.")).toBeVisible();
    expect(agenda.queryByRole("link", {name: /Past report/})).toBeNull();
    expect(agenda.getAllByRole("link")).toHaveLength(7);
    expect(agenda.getByRole("link", {name: /FOMC policy decision.*Time TBD/})).toBeVisible();
    const filter = agenda.getByRole("combobox", {name: "Filter economic releases"});
    await user.click(filter);
    await user.click(screen.getByRole("option", {name: "Consumer Price Index"}));
    expect(agenda.getByRole("link")).toHaveTextContent(/Consumer Price Index.*8:30 AM ET/);
    expect(agenda.getByRole("link")).toHaveAttribute("href", "https://example.com/6");
    await user.click(filter);
    await user.click(screen.getByRole("option", {name: "All releases"}));
    expect(agenda.getAllByRole("link")).toHaveLength(7);
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it("groups releases and earnings by Eastern day across the new year and refreshes both sources", async () => {
    vi.useFakeTimers({toFake: ["Date"]});
    vi.setSystemTime(new Date("2027-01-01T01:00:00Z")); // Dec 31 in New York.
    window.history.replaceState({}, "", "/?view=calendar");
    const user = userEvent.setup();
    const events = [
      ["2026-12-31", "21:00", "Evening report"],
      ["2027-01-08", "08:30", "Employment Situation"],
      ["2027-01-13", "08:30", "Consumer Price Index"],
      ["2027-01-28", "08:30", "GDP"],
      ["2027-01-28", "08:30", "PCE inflation"],
      ["2027-01-28", "14:00", "FOMC policy decision"],
    ].map(([date, time_et, title], i) => ({date, time_et, title, source_url: "https://example.com/" + i}));
    const report = {...earningsReport("ACME").events[0], date: "2027-01-28"};
    const fetchMock = installFetch(() => response({events: [report], warnings: [], end_date: "2027-01-31"}), {events});
    render(<App/>);
    const today = within(await screen.findByRole("region", {name: /December 31, 2026/}));
    expect(await today.findByRole("link", {name: /Evening report.*9:00 PM ET/})).toBeVisible();
    const agenda = within(await screen.findByRole("region", {name: /January 28, 2027/}));
    expect(await agenda.findByRole("link", {name: /ACME/})).toBeVisible();
    expect(agenda.getAllByRole("link")).toHaveLength(4);
    for (const [index, name] of [[3, "GDP"], [4, "PCE inflation"]] as const) {
      expect(agenda.getByRole("link", {name: name + " 8:30 AM ET"}))
        .toHaveAttribute("href", "https://example.com/" + index);
    }
    expect(agenda.getByRole("link", {name: /FOMC policy decision.*2:00 PM ET/})).toBeVisible();
    await user.click(screen.getByRole("button", {name: "Economic"}));
    expect(screen.queryByRole("link", {name: /ACME/})).toBeNull();
    await user.click(screen.getByRole("button", {name: "All events"}));
    expect(screen.getByRole("link", {name: /ACME/})).toBeVisible();
    fetchMock.mockClear();
    await user.click(screen.getByRole("button", {name: "Refresh calendar"}));
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/earnings"]);
  });

  it("shows the last earnings calendar immediately on return and replaces it when the new request finishes", async () => {
    window.history.replaceState({}, "", "/");
    let finish!: (value: Response) => void;
    const pending = new Promise<Response>(resolve => { finish = resolve; });
    const earnings = vi.fn().mockImplementationOnce(() => response(earningsReport("FIRST"))).mockReturnValue(pending);
    installFetch(earnings);
    const user = userEvent.setup();
    render(<App />);
    const nav = within(screen.getByRole("navigation", {name: "Primary navigation"}));
    expect(earnings).not.toHaveBeenCalled();
    await user.click(nav.getByRole("link", {name: "Calendar"}));
    expect(await screen.findByText("FIRST Corporation")).toBeVisible();
    await user.click(nav.getByRole("link", {name: "Market"}));
    expect(screen.queryByText("FIRST Corporation")).not.toBeInTheDocument();
    expect(earnings.mock.calls).toEqual([["/api/earnings"]]);
    await user.click(nav.getByRole("link", {name: "Calendar"}));
    expect(earnings.mock.calls).toEqual([["/api/earnings"], ["/api/earnings"]]);
    expect(screen.getByText("FIRST Corporation")).toBeVisible();
    await act(async () => { finish(await response(earningsReport("NEXT"))); });
    expect(await screen.findByText("NEXT Corporation")).toBeVisible();
    expect(screen.queryByText("FIRST Corporation")).not.toBeInTheDocument();
  });

  it("shows a stale earnings response while waiting once for its replacement", async () => {
    window.history.replaceState({}, "", "/?view=calendar");
    let finish!: (value: Response) => void;
    const pending = new Promise<Response>(resolve => { finish = resolve; });
    const earnings = vi.fn((url: string) => url === "/api/earnings"
      ? response(earningsReport("STALE", true)) : pending);
    installFetch(earnings);
    render(<App />);
    expect(await screen.findByText("STALE Corporation")).toBeVisible();
    expect(earnings.mock.calls).toEqual([["/api/earnings"], ["/api/earnings?wait=true"]]);
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 5 * 60_000);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(screen.getByText("STALE Corporation")).toBeVisible();
    await act(async () => { finish(await response(earningsReport("FRESH"))); });
    expect(await screen.findByText("FRESH Corporation")).toBeVisible();
    expect(screen.queryByText("STALE Corporation")).not.toBeInTheDocument();
    expect(earnings.mock.calls).toEqual([["/api/earnings"], ["/api/earnings?wait=true"]]);
  });

  it("updates sectors after a new close and catches up when the tab returns", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/");
    let closeDate = "2026-12-08";
    let dailyReturn = 1;
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      if (String(input) === "/api/market/summary") return response({
        indicators: [], warnings: [], as_of: closeDate,
        sectors: [{ ticker: "XLK", name: "Technology", as_of: closeDate, day_pct: dailyReturn, month_pct: 2, ytd_pct: 3 }],
      });
      return response({events: [], warnings: []});
    });
    vi.stubGlobal("fetch", fetchMock);
    await act(async () => { render(<App />); });
    expect(screen.getByText("+1.00%")).toBeInTheDocument();
    expect(screen.getByRole("main")).not.toHaveTextContent(/\bUpdated\b/i);
    closeDate = "2026-12-09";
    dailyReturn = 2;
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
    expect(screen.getByText("+2.00%")).toBeInTheDocument();
    closeDate = "2026-12-10";
    dailyReturn = 3;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
      window.dispatchEvent(new Event("focus"));
    });
    expect(screen.getByText("+3.00%")).toBeInTheDocument();
  });

  it("returns to Market from Calendar via the brand", async () => {
    window.history.replaceState({}, "", "/?view=calendar");
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    const brand = screen.getByRole("link", {name: "Vane — open Market overview"});
    expect(brand).toHaveTextContent("Vane");
    await user.click(brand);
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
  });

  it.each(["/?view=research", "/?ticker=AAPL"])("opens retired bookmark %s on Market", async url => {
    const fetchMock = installFetch();
    window.history.replaceState({}, "", url);
    render(<App />);
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/market/summary"]);
  });

  it("syncs navigation when a legacy ticker URL appears in browser history", async () => {
    window.history.replaceState({}, "", "/?view=calendar");
    installFetch();
    render(<App />);
    await screen.findByRole("heading", {name: "Calendar"});
    act(() => {
      window.history.pushState({}, "", "/?ticker=AAPL");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });
});
