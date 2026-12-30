import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import OptionsMonitor from "../../features/options/OptionsMonitor";
import { TabCacheProvider } from "../../lib/tabCache";
import { daysToExpiration, expirationPosition, selectStrike, strikePrice, twoSided, type CallChain, type PutChain, type OptionQuote } from "../../features/options/options";
import { useOptionChain } from "../../features/options/useOptionChain";

const putMode = { side: "put", onStrategy: vi.fn() } as const;
const quote: OptionQuote = {
  symbol: "QQQ301115P00475000", strike: 475, bid: 4.9, ask: 5.1, last_price: 4.6, iv: 0.26,
  last_trade_at: "2030-10-16T15:00:00Z",
};
const payload: PutChain = {
  ticker: "QQQ", spot: 500, quote_as_of: null, fetched_at: "2030-10-16T21:00:00Z",
  expiry: "2030-11-15", expirations: ["2030-11-15"], dte: 30,
  puts: [quote, { ...quote, strike: 480, symbol: "QQQ301115P00480000" }],
};

const install = (data: PutChain | CallChain) => vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => data })));

function switchTo(ticker: string) {
  fireEvent.change(screen.getByRole("combobox", { name: "Stock or ETF ticker" }), { target: { value: ticker } });
  fireEvent.click(screen.getByRole("button", { name: "Load option chain" }));
}

function chainFor(ticker: string) {
  return { ...payload, ticker, puts: payload.puts.map(row => ({
    ...row, symbol: row.symbol.replace("QQQ", ticker.replace("-", "")),
  })) };
}

it("distinguishes thousandth-dollar strikes without padding whole dollars", () => {
  expect([100, 100.125, 100.13, 100.5].map(strikePrice)).toEqual(["$100", "$100.125", "$100.13", "$100.50"]);
});

describe("Option chain tab cache", () => {
  const options = <TabCacheProvider><OptionsMonitor {...putMode}/></TabCacheProvider>;
  const away = <TabCacheProvider>{null}</TabCacheProvider>;
  const response = (data: PutChain) => ({ ok: true, json: async () => data });

  it("respects the provider's next automatic check while allowing manual refresh", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2030-10-16T17:00:00Z"));
    install({ ...payload, quote_kind: "delayed", refresh_after: "2030-10-16T17:30:00Z" });
    render(options);
    await act(async () => { await vi.advanceTimersByTimeAsync(25 * 60_000); });
    expect(fetch).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
    expect(fetch).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("paints a saved chain during a slow first fetch, then replaces it with fresh quotes", async () => {
    vi.useFakeTimers();
    let finish!: (data: ReturnType<typeof response>) => void;
    const live = new Promise<ReturnType<typeof response>>(resolve => { finish = resolve; });
    const load = vi.fn((url: string) => url.endsWith("/saved")
      ? response({ ...payload, quote_cached: true }) : live);
    vi.stubGlobal("fetch", load);
    render(options);
    expect(load).toHaveBeenCalledTimes(1);
    const expiration = screen.getByRole("combobox", {name: "Expiration"});
    expect(expiration).toBeDisabled();
    expect(expiration).toHaveTextContent("Loading…");
    expect(screen.getByText("Loading expiration payoff…")).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(load.mock.calls[1][0]).toBe("/api/puts/QQQ/saved");
    expect(expiration).toBeEnabled();
    expect(screen.queryByText("Loading expiration payoff…")).toBeNull();
    expect(screen.getByText(/^Saved bid \/ ask · Oct 16, 2030/)).toBeVisible();
    expect(screen.getByText("$490.00")).toBeVisible();
    await act(async () => { finish(response({ ...payload, puts: [{...quote, bid: 5}] })); });
    expect(screen.queryByText(/^Saved bid/)).toBeNull();
    expect(screen.getByText("$500.00", {selector: ".pm-metrics dd"})).toBeVisible();
  });

  it("drops an older preview when the new default expiration has no quotes", async () => {
    vi.useFakeTimers();
    let finish!: (data: ReturnType<typeof response>) => void;
    const live = new Promise<ReturnType<typeof response>>(resolve => { finish = resolve; });
    vi.stubGlobal("fetch", (url: string) => url.endsWith("/saved")
      ? response({ ...payload, quote_cached: true }) : live);
    render(options);
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(screen.getByRole("table")).toBeVisible();
    await act(async () => { finish(response({
      ...payload, expiry: "2030-12-20", expirations: ["2030-11-15", "2030-12-20"], puts: [],
    })); });
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("combobox", { name: "Expiration" })).toHaveTextContent("Dec 20");
  });

  it("cancels a pending saved quote once the live chain arrives", async () => {
    vi.useFakeTimers();
    let live!: (data: ReturnType<typeof response>) => void;
    let disk!: (data: ReturnType<typeof response>) => void;
    let savedSignal!: AbortSignal;
    vi.stubGlobal("fetch", (url: string, {signal}: {signal: AbortSignal}) => new Promise<ReturnType<typeof response>>(resolve => {
      if (url.endsWith("/saved")) {
        disk = resolve;
        savedSignal = signal;
      } else live = resolve;
    }));
    render(options);
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(savedSignal.aborted).toBe(false);
    await act(async () => { live(response(payload)); });
    expect(savedSignal.aborted).toBe(true);
    await act(async () => { disk(response({ ...payload, quote_cached: true, puts: [{...quote, bid: 5}] })); });
    expect(screen.queryByText(/^Saved bid/)).toBeNull();
    expect(screen.getByText("$490.00")).toBeVisible();
  });

  it("cancels both pending requests when switching tickers", async () => {
    vi.useFakeTimers();
    const requests: AbortSignal[] = [];
    vi.stubGlobal("fetch", (url: string, {signal}: {signal: AbortSignal}) => {
      if (url === "/api/puts/SPY") return response(chainFor("SPY"));
      requests.push(signal);
      return new Promise(() => {});
    });
    render(options);
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(requests).toHaveLength(2);
    await act(async () => { switchTo("SPY"); });
    expect(requests.every(signal => signal.aborted)).toBe(true);
    expect(screen.getByRole("table", {name: /SPY puts/})).toBeVisible();
  });

  it("restores a matching chain synchronously, honors Refresh and isolates new App sessions", async () => {
    const load = vi.fn().mockResolvedValueOnce(response(payload))
      .mockResolvedValueOnce(response(chainFor("SPY")))
      .mockResolvedValueOnce(response({ ...payload, puts: [{ ...quote, bid: 5 }] }))
      .mockReturnValue(new Promise(() => {}));
    vi.stubGlobal("fetch", load);
    const view = render(options);
    await screen.findByRole("table");
    switchTo("SPY");
    await screen.findByRole("table", { name: /SPY puts/ });
    switchTo("QQQ");
    expect(screen.getByRole("table", { name: /QQQ puts/ })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    view.rerender(away);
    view.rerender(options);
    expect(screen.getByText(/^Saved bid \/ ask · Oct 16, 2030/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Pinned" })).toBeVisible();
    expect(load).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(screen.getByText("$490.00")).toBeVisible();
    expect(load.mock.calls.at(-1)![0]).toBe("/api/puts/QQQ?expiry=2030-11-15&refresh=true");
    await screen.findByText("$500.00", { selector: ".pm-metrics dd" });
    view.unmount();
    render(options);
    expect(screen.getByText(/Loading QQQ option chain/)).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    expect(load).toHaveBeenCalledTimes(4);
  });

  it("rechecks old quotes in place, marks failed updates and bounds how long they can be reused", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2030-10-16T22:00:00Z"));
    const load = vi.fn().mockResolvedValueOnce(response(payload)).mockRejectedValue(new Error("offline"));
    vi.stubGlobal("fetch", load);
    const view = render(options);
    await screen.findByRole("table");
    view.rerender(away);
    vi.setSystemTime(Date.now() + 61_000);
    view.rerender(options);
    expect(screen.getByRole("table")).toBeVisible();
    expect(await screen.findByText(/^Refresh failed · Saved bid \/ ask/)).toBeVisible();
    expect(load).toHaveBeenCalledTimes(2);
    view.rerender(away);
    vi.setSystemTime(Date.now() + 15 * 60_000);
    view.rerender(options);
    expect(screen.queryByRole("table")).toBeNull();
    expect(await screen.findByText("The option chain is unavailable.")).toBeVisible();
  });

  it("does not reuse same-day contracts or display an expired response", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2030-11-15T18:00:00Z"));
    install({ ...payload, dte: 0 });
    const view = render(options);
    await screen.findByRole("table");
    view.rerender(away);
    view.rerender(options);
    expect(screen.queryByRole("table")).toBeNull();
    await screen.findByRole("table");
    view.rerender(away);
    vi.setSystemTime(new Date("2030-11-16T18:00:00Z"));
    view.rerender(options);
    expect(await screen.findByText("The option chain is unavailable.")).toBeVisible();
    expect(screen.queryByRole("slider")).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("selects a contract in the new default chain after a retirement response", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2030-10-16T17:00:00Z"));
    const next = {...quote, symbol: "QQQ301220P00475000"};
    const expirations = ["2030-12-20"];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response(payload))
      .mockResolvedValueOnce(response({...payload, expiry: null, dte: null, puts: [], expirations}))
      .mockResolvedValue(response({...payload, expiry: expirations[0], puts: [next], expirations})));
    const {result} = renderHook(() => useOptionChain("QQQ", "put", null));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.contract?.symbol).toBe(quote.symbol);
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
    expect(result.current.symbol).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
    expect(result.current.displayedExpiry).toBe(expirations[0]);
    expect(result.current.contract?.symbol).toBe(next.symbol);
  });

  it("discards a previously valid expiration once the provider stops listing it", async () => {
    const load = vi.fn().mockResolvedValueOnce(response(payload))
      .mockResolvedValueOnce(response({ ...payload, expiry: null, dte: null, puts: [], expirations: ["2030-12-20"] }))
      .mockReturnValue(new Promise(() => {}));
    vi.stubGlobal("fetch", load);
    const view = render(options);
    await screen.findByRole("table");
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await screen.findByText("No contracts available");
    view.rerender(away);
    view.rerender(options);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
    expect(load).toHaveBeenCalledTimes(3);
  });
});

describe("Chain analytics", () => {
  const strikes = [
    { strike: 475, call_volume: 1234, put_volume: 0, call_oi: 75, put_oi: 2800, call_iv: .25, put_iv: .26 },
    { strike: 480, call_volume: 24, put_volume: 53, call_oi: 90, put_oi: 125, call_iv: .234, put_iv: null },
    { strike: 500, call_volume: 63, put_volume: 32, call_oi: 31, put_oi: 38, call_iv: .21, put_iv: .22 },
  ];

  it("uses chain spot for the move and lets users explore both sides without fetching again", async () => {
    const move = { strike: 500, premium: 20, lower: 480, upper: 520 };
    install({ ...payload, quote_kind: "delayed", spot: 498.5, analytics: { move, strikes } });
    render(<OptionsMonitor {...putMode}/>);
    const panel = within(await screen.findByRole("region", { name: "Chain analytics" }));
    expect(panel.getByRole("heading", { name: "Implied move" })).toBeVisible();
    for (const value of ["±$20.00", "±4.01%", "$480.00", "$520.00"]) expect(panel.getByText(value)).toBeVisible();
    expect(panel.getByRole("slider", { name: "Volume by strike" }))
      .toHaveAttribute("aria-valuetext", "$475 strike, Calls 1,234, Puts 0");
    fireEvent.click(panel.getByRole("button", { name: "Open interest" }));
    expect(panel.getByRole("slider", { name: "Open interest by strike" }))
      .toHaveAttribute("aria-valuetext", "$475 strike, Calls 75, Puts 2,800");
    fireEvent.click(panel.getByRole("button", { name: "IV skew" }));
    const skew = panel.getByRole("slider", { name: "IV skew by strike" });
    fireEvent.keyDown(skew, { key: "ArrowRight" });
    expect(skew).toHaveAttribute("aria-valuetext", "$480 strike, Calls 23.4%, Puts —");
    expect(screen.getByRole("button", { name: "Select $475 put", pressed: true })).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps activity without a straddle and clears it when the next chain has no analytics", async () => {
    install({ ...payload, quote_kind: "delayed", analytics: { move: null, strikes } });
    render(<OptionsMonitor {...putMode}/>);
    const panel = within(await screen.findByRole("region", { name: "Chain analytics" }));
    expect(panel.queryByText(/±/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Select $480 put" }));
    expect(panel.getByRole("slider", { name: "Volume by strike" }))
      .toHaveAttribute("aria-valuetext", "$480 strike, Calls 24, Puts 53");
    install(chainFor("SPY"));
    switchTo("SPY");
    await screen.findByRole("table", { name: /SPY puts/ });
    expect(screen.queryByRole("region", { name: "Chain analytics" })).toBeNull();
  });
});

describe("Covered calls", () => {
  const callMode = { side: "call", onStrategy: vi.fn() } as const;
  function callsFor(ticker: string): CallChain {
    const { puts, ...metadata } = chainFor(ticker);
    return { ...metadata, calls: puts.map((row, i) => ({
      ...row, strike: i ? 525 : 510, symbol: ticker + "301115C00" + (i ? "525" : "510") + "000",
      bid: 2, ask: 2.5,
    })) };
  }

  it("prices 100 shares and one short call, including a custom basis and midpoint fill", async () => {
    install(callsFor("QQQ"));
    const { container } = render(<OptionsMonitor {...callMode}/>);
    await screen.findByRole("heading", { name: "QQQ $525 call" });
    expect(fetch).toHaveBeenCalledWith("/api/calls/QQQ", expect.anything());
    expect(screen.getByRole("table", { name: /QQQ calls/ })).toBeVisible();
    expect(container.querySelector(".pm-quote-status")).toBeNull();
    const basis = screen.getByLabelText("Cost basis / share");
    expect(basis).toHaveValue("500.00");
    const metrics = container.querySelector(".pm-metrics")!;
    expect(metrics).toHaveTextContent("Gross credit$200.00");
    expect(metrics).toHaveTextContent("Max profit$2,700.00");
    expect(metrics).toHaveTextContent("Break-even at expiry$498.00");
    expect(container.querySelector(".pm-stock-risk")).toHaveTextContent("Max loss $49,800.00");
    fireEvent.change(basis, { target: { value: "505.25" } });
    fireEvent.click(screen.getByRole("combobox", { name: "Assumed fill" }));
    fireEvent.click(screen.getByRole("option", { name: "Midpoint" }));
    expect(metrics).toHaveTextContent("Max profit$2,200.00");
    expect(metrics).toHaveTextContent("Break-even at expiry$503.00");
    expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", "$500.00, profit / loss −$300");
    fireEvent.click(screen.getByRole("button", { name: "Select $510 call" }));
    expect(basis).toHaveValue("505.25");
    expect(metrics).toHaveTextContent("Max profit$675.00");
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("handles a loss even at assignment, invalid input and resetting to spot", async () => {
    install(callsFor("QQQ"));
    render(<OptionsMonitor {...callMode}/>);
    const basis = await screen.findByLabelText("Cost basis / share");
    fireEvent.change(basis, { target: { value: "530" } });
    expect(screen.getByText("Loss at every price")).toBeVisible();
    expect(screen.getByText("-$300.00")).toBeVisible();
    expect(screen.queryByText("Max profit")).toBeNull();
    for (const value of ["", "0", "-1", "NaN", "3e2"]) {
      fireEvent.change(basis, { target: { value } });
      expect(basis).toHaveAttribute("aria-invalid", "true");
      expect(screen.queryByRole("slider")).toBeNull();
    }
    fireEvent.click(screen.getByRole("button", { name: "Use spot" }));
    expect(screen.getByRole("slider").getAttribute("aria-valuetext")).toContain("+$200");
  });

  it("keeps put and call pins separate and isolates share costs by ticker", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const ticker = url.split("/")[3].split("?")[0];
      return { ok: true, json: async () => url.includes("/calls/") ? callsFor(ticker) : chainFor(ticker) };
    }));
    const view = render(<OptionsMonitor {...putMode}/>, { wrapper: TabCacheProvider });
    fireEvent.click(await screen.findByRole("button", { name: "Pin contract" }));
    expect(view.container.querySelector(".pm-quote-status")).toBeNull();
    view.rerender(<OptionsMonitor {...callMode}/>);
    fireEvent.click(await screen.findByRole("button", { name: "Select $510 call" }));
    fireEvent.change(screen.getByLabelText("Cost basis / share"), { target: { value: "490" } });
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    expect(localStorage.getItem("disclosed.put-ticker.v1")).toBe("QQQ");
    expect(JSON.parse(localStorage.getItem("disclosed.qqq.pinned-call.v1")!)).toMatchObject({strike: 510});
    expect(JSON.parse(localStorage.getItem("disclosed.qqq.pinned-put.v1")!)).toMatchObject({strike: 475});
    switchTo("AAPL");
    expect(await screen.findByLabelText("Cost basis / share")).toHaveValue("500.00");
    expect(screen.queryByText(/Pinned QQQ/)).toBeNull();
    switchTo("QQQ");
    expect(await screen.findByRole("heading", { name: "QQQ $510 call" })).toBeVisible();
    expect(screen.getByLabelText("Cost basis / share")).toHaveValue("490");
    view.rerender(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("heading", { name: "QQQ $475 put" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Pinned" })).toBeVisible();
    expect(screen.queryByLabelText("Cost basis / share")).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("does not display a put response in covered call mode", async () => {
    install(payload);
    render(<OptionsMonitor {...callMode}/>);
    expect(await screen.findByText("The option chain is unavailable.")).toBeVisible();
    expect(screen.queryByRole("slider")).toBeNull();
  });
});

describe("Options monitor tickers", () => {
  it("keeps separate pins, uses the matching volatility index and remembers the last loaded ticker", async () => {
    const fetcher = vi.fn(async (url: string) => ({
      ok: true, json: async () => chainFor(url.split("/")[3].split("?")[0]),
    }));
    vi.stubGlobal("fetch", fetcher);
    const view = render(<OptionsMonitor {...putMode} vxn={21} vix={17}/>);
    fireEvent.click(await screen.findByRole("button", { name: "Select $480 put" }));
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    switchTo(" spy ");
    expect(await screen.findByRole("heading", { name: "SPY $475 put" })).toBeVisible();
    expect(screen.getByText("17.00")).toBeVisible();
    expect(screen.getByRole("link", { name: "View VIX on TradingView" })).toBeVisible();
    expect(screen.queryByText(/VXN|Pinned QQQ/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    switchTo("aapl");
    expect(await screen.findByRole("slider", { name: "AAPL price at expiration" })).toBeVisible();
    expect(screen.queryByText(/VXN|VIX|Pinned SPY/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View Cboe chain" })).toHaveAttribute("href", "https://www.cboe.com/data/quotes/AAPL/options");
    expect(screen.getByRole("table", { name: /AAPL puts/ })).toBeVisible();
    switchTo("QQQ");
    expect(await screen.findByRole("heading", { name: "QQQ $480 put" })).toBeVisible();
    expect(screen.getByText(/Pinned QQQ/)).toBeVisible();
    switchTo("SPY");
    expect(await screen.findByText(/Pinned SPY/)).toBeVisible();
    await screen.findByRole("slider", { name: "SPY price at expiration" });
    view.unmount();
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("heading", { name: "SPY $475 put" })).toBeVisible();
    expect(fetcher.mock.calls.map(call => call[0])).toEqual([
      "/api/puts/QQQ", "/api/puts/SPY", "/api/puts/AAPL", "/api/puts/QQQ?expiry=2030-11-15",
      "/api/puts/SPY?expiry=2030-11-15", "/api/puts/SPY?expiry=2030-11-15",
    ]);
  });

  it("suggests by company or ticker and only loads a chain after selection", async () => {
    const user = userEvent.setup();
    const fetcher = vi.fn(async (url: string) => ({
      ok: true, json: async () => chainFor(url.split("/")[3].split("?")[0]),
    }));
    vi.stubGlobal("fetch", fetcher);
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("table");
    const search = () => screen.getByRole("combobox", {name: "Stock or ETF ticker"});
    await user.clear(search());
    expect(screen.getByRole("option", {name: /SPY .*S&P 500/})).toBeVisible();
    await user.keyboard("nvid");
    expect(fetcher).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("option", {name: /NVDA NVIDIA/}));
    await screen.findByRole("table", {name: /NVDA puts/});
    expect(screen.queryByRole("listbox")).toBeNull();
    await user.clear(search());
    await user.keyboard("brk.b{ArrowDown}");
    const selected = screen.getByRole("option", {name: /BRK.B Berkshire/, selected: true});
    expect(search()).toHaveAttribute("aria-activedescendant", selected.id);
    await user.keyboard("{Enter}");
    await screen.findByRole("table", {name: /BRK-B puts/});
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual(["/api/puts/QQQ", "/api/puts/NVDA", "/api/puts/BRK-B"]);
  });

  it("finds REMX by a partial fund name and loads puts only after a click", async () => {
    const user = userEvent.setup();
    const load = vi.fn().mockResolvedValueOnce(Response.json(payload))
      .mockResolvedValueOnce(Response.json(chainFor("REMX")));
    vi.stubGlobal("fetch", load);
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("table");
    await user.clear(screen.getByRole("combobox", {name: "Stock or ETF ticker"}));
    await user.keyboard("rare earth");
    expect(load).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("option", {name: /REMX .*Rare Earth/i}));
    expect(await screen.findByRole("table", {name: /REMX puts/})).toBeVisible();
    expect(load.mock.calls.map(([url]) => url)).toEqual(["/api/puts/QQQ", "/api/puts/REMX"]);
  });

  it("cancels suggestions and accepts both a full name and a ticker outside the list", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true, json: async () => chainFor(url.split("/")[3].split("?")[0]),
    })));
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("table");
    const search = () => screen.getByRole("combobox", {name: "Stock or ETF ticker"});
    await user.clear(search());
    await user.keyboard("spy{Escape}");
    expect(search()).toHaveValue("QQQ");
    expect(search()).toHaveAttribute("aria-expanded", "false");
    await user.clear(search());
    await user.keyboard("apple{Enter}");
    await screen.findByRole("table", {name: /AAPL puts/});
    await user.clear(search());
    await user.keyboard("ZZZZ");
    expect(screen.getByText(/No matches/)).toBeVisible();
    await user.keyboard("{Enter}");
    await screen.findByRole("table", {name: /ZZZZ puts/});
  });

  it("submits only valid tickers and accepts class shares", async () => {
    const fetcher = vi.fn(async (url: string) => ({
      ok: true, json: async () => url.includes("BRK-B") ? chainFor("BRK-B") : payload,
    }));
    vi.stubGlobal("fetch", fetcher);
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("table");
    switchTo("../SPY");
    expect(screen.getByRole("alert")).toBeVisible();
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("heading", { name: "QQQ $475 put" })).toBeVisible();
    switchTo("brk.b");
    await screen.findByRole("table", { name: /BRK-B puts/ });
    expect(screen.getByRole("combobox", { name: "Stock or ETF ticker" })).toHaveValue("BRK-B");
    expect(fetcher.mock.calls.map(call => call[0])).toEqual(["/api/puts/QQQ", "/api/puts/BRK-B"]);
  });

  it("aborts old requests and discards responses from a different ticker", async () => {
    const fetcher = vi.fn().mockReturnValueOnce(new Promise(() => {}))
      .mockResolvedValue({ ok: true, json: async () => payload });
    vi.stubGlobal("fetch", fetcher);
    render(<OptionsMonitor {...putMode}/>);
    switchTo("MSFT");
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    expect(await screen.findByText("The option chain is unavailable.")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByText(/QQQ/)).not.toBeInTheDocument();
    expect(localStorage.getItem("disclosed.put-ticker.v1")).toBeNull();
  });
});

describe("Put decisions", () => {
  it("selects a usable comparison quote near 5% OTM and detects crossed markets", () => {
    expect(twoSided({ bid: 0, ask: 4 })).toBe(false);
    expect(twoSided({ bid: 5, ask: 4 })).toBe(false);
    expect(selectStrike([{ ...quote, bid: 0, strike: 474 }, quote], 500, null)).toBe(quote);
    expect(selectStrike([], 500, null)).toBeUndefined();
    expect(selectStrike([{ ...quote, strike: 480 }, { ...quote, strike: 470 }], 500, null)?.strike).toBe(480);
    expect(expirationPosition(475, 4.90).pnlAt(450)).toBeCloseTo(-2010);
    expect(daysToExpiration("2030-11-15", "2030-11-16")).toBeNull();
  });
  it("prefers provider IV over the trade estimate and links to VXN", async () => {
    install({ ...payload, puts: [{ ...quote, trade_iv_estimate: .21 }] });
    render(<OptionsMonitor {...putMode} vxn={22}/>);
    const chain = within(await screen.findByRole("table", { name: /descending strike/ }));
    expect(chain.getByRole("columnheader", { name: "IV" })).toBeVisible();
    expect(chain.getByText("26.0%")).toBeVisible();
    expect(chain.queryByText("trade est.")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View VXN on TradingView" })).toBeVisible();
  });
  it("explores expiration prices and contract profit or loss directly on the chart", async () => {
    install(payload);
    render(<OptionsMonitor {...putMode}/>);
    const chart = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    expect(chart).toHaveAttribute("tabindex", "0");

    fireEvent.keyDown(chart, { key: "Home" });
    const minimum = Number(chart.getAttribute("aria-valuemin"));
    expect(Number(chart.getAttribute("aria-valuenow"))).toBe(minimum);
    const loss = expirationPosition(475, 4.9).pnlAt(minimum);
    expect(loss).toBeLessThan(0);
    const formattedLoss = Math.abs(loss).toLocaleString("en-US", { maximumFractionDigits: 2 });
    expect(chart.getAttribute("aria-valuetext")).toMatch(/[-−]\$/);
    expect(chart.getAttribute("aria-valuetext")).toContain(formattedLoss);

    fireEvent.keyDown(chart, { key: "ArrowRight" });
    expect(Number(chart.getAttribute("aria-valuenow"))).toBeGreaterThan(minimum);
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(Number(chart.getAttribute("aria-valuenow"))).toBe(minimum);
    fireEvent.keyDown(chart, { key: "End" });
    expect(Number(chart.getAttribute("aria-valuenow"))).toBe(Number(chart.getAttribute("aria-valuemax")));
    expect(chart.getAttribute("aria-valuetext")).toContain("+$490");
  });
  it("updates the visible payoff at a hovered price and at a tapped break-even", async () => {
    install(payload);
    render(<OptionsMonitor {...putMode}/>);
    const chart = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    const panel = screen.getByRole("region", { name: "Expiration payoff" });
    const bounds = new DOMRect(30, 0, 600, 250);
    vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(bounds);
    const min = Number(chart.getAttribute("aria-valuemin"));
    const max = Number(chart.getAttribute("aria-valuemax"));
    const pointerAt = (type: string, price: number) => fireEvent(chart, new MouseEvent(type, {
      clientX: bounds.left + bounds.width * (price - min) / (max - min), bubbles: true,
    }));

    pointerAt("pointermove", 450);
    expect(panel).toHaveTextContent("QQQ at expiration$450.00");
    expect(panel).toHaveTextContent("Profit / loss−$2,010");
    pointerAt("pointerdown", 470.1);
    expect(panel).toHaveTextContent("QQQ at expiration$470.10");
    expect(panel).toHaveTextContent("Profit / loss$0");
  });
  it("calculates fills and pins a chosen contract across visits", async () => {
    install(payload);
    const first = render(<OptionsMonitor {...putMode} vxn={22}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    const header = first.container.querySelector(".pm-header")!;
    expect(header).toHaveTextContent("QQQ share price$500.00");
    expect(header).toHaveTextContent("VXN · 30-day index volatility22.00");
    expect(header).not.toHaveTextContent("2030");
    expect(screen.getByText("$490.00")).toBeInTheDocument();
    const selectedQuote = screen.getByLabelText("Selected contract quote");
    expect(selectedQuote).toHaveTextContent("Bid / share$4.90");
    expect(selectedQuote).toHaveTextContent("Ask / share$5.10");
    expect(selectedQuote).toHaveTextContent("Spread / share$0.20 4.0% of mid");
    expect(screen.getByText("5.98% below spot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("combobox", { name: "Assumed fill" }));
    fireEvent.click(screen.getByRole("option", { name: "Midpoint" }));
    expect(screen.getByText("$500.00", { selector: ".pm-metrics dd" })).toBeInTheDocument();
    expect(screen.getByText("6.00% below spot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Select $480 put" }));
    expect(screen.getByRole("button", { name: "Select $480 put", pressed: true })).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Assumed fill" })).toHaveTextContent("Bid");
    expect(screen.getByText("$475.10", { selector: ".pm-metrics dd" })).toBeVisible();
    expect(vi.mocked(fetch).mock.calls.every(([url]) => !String(url).includes("/api/calendar"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    first.unmount();
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pinned", pressed: true })).toBeInTheDocument();
    expect(screen.getByText("Pinned bid $4.90 / share · IV 26.0%")).toBeInTheDocument();
  });
  it("compares a pinned premium only against a newer observation of the same price type", async () => {
    const traded = { ...quote, bid: null, ask: null, iv: null, last_price: 4.6, trade_iv_estimate: 0.23 };
    let live = { ...payload, puts: [traded] } as PutChain;
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => live })));
    render(<OptionsMonitor {...putMode}/>);
    fireEvent.click(await screen.findByRole("button", { name: "Pin contract" }));
    expect(screen.getByText("Pinned last trade $4.60 / share · est. IV 23.0%")).toBeInTheDocument();
    live = { ...payload, puts: [{ ...traded, last_price: 5.1 }] };
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await screen.findByText("$510.00", { selector: "dd" });
    expect(screen.queryByText(/Premium change/)).not.toBeInTheDocument();
    live = { ...payload, puts: [{ ...traded, last_price: 5.1, last_trade_at: "2030-10-16T16:01:00Z" }] };
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Premium change +$50 / contract")).toBeInTheDocument();
    live = { ...payload, quote_as_of: "2030-10-16T20:01:00Z" };
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await screen.findByText("Provider bid / ask");
    expect(screen.queryByText(/Premium change/)).not.toBeInTheDocument();
  });
  it("keeps quotes usable and reports a failed pin when browser storage is blocked", async () => {
    const blocked = () => { throw new DOMException("Storage denied", "SecurityError"); };
    vi.stubGlobal("localStorage", {getItem: blocked, setItem: blocked});
    install(payload);
    render(<OptionsMonitor {...putMode}/>);
    fireEvent.click(await screen.findByRole("button", {name: "Pin contract"}));
    expect(screen.getByText("This browser could not save the pinned contract.")).toBeVisible();
    expect(screen.getByRole("button", {name: "Pin contract"})).toBeEnabled();
  });
  it("reopens a pin saved without quote history", async () => {
    localStorage.setItem("disclosed.qqq.pinned-put.v1", JSON.stringify({ symbol: quote.symbol, strike: quote.strike, expiry: payload.expiry }));
    install(payload);
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("button", { name: "Pinned", pressed: true })).toBeInTheDocument();
    expect(screen.queryByText(/Premium change/)).not.toBeInTheDocument();
  });
  it("opens the expiration menu outside the chain panel and supports keyboard selection, search and dismissal", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2030-10-17T02:00:00Z")); // Oct 16 in New York.
    const second = "2031-01-03";
    const expirations = ["2030-10-16", payload.expiry!, second];
    const mock = vi.fn(async (url: string) => ({ ok: true, json: async () => ({
      ...payload, expirations, expiry: url.includes(second) ? second : payload.expiry,
    }) }));
    vi.stubGlobal("fetch", mock);
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    const picker = screen.getByRole("combobox", { name: "Expiration" });
    fireEvent.keyDown(picker, { key: "ArrowDown" });
    const list = screen.getByRole("listbox");
    expect(list.parentElement).toBe(document.body);
    expect(within(list).getByRole("option", { name: "Nov 15 (30d)" })).toHaveAttribute("aria-selected", "true");
    expect(within(list).getByRole("option", { name: "Oct 16 (0d)" })).toBeVisible();
    fireEvent.keyDown(picker, { key: "j" });
    expect(picker).toHaveAttribute("aria-activedescendant", within(list).getByRole("option", { name: "Jan 3, 2031 (79d)" }).id);
    fireEvent.keyDown(picker, { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(picker).toHaveTextContent("Nov 15 (30d)");
    fireEvent.click(picker);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    fireEvent.click(picker);
    fireEvent.keyDown(picker, { key: "Tab" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    fireEvent.keyDown(picker, { key: "End" });
    fireEvent.keyDown(picker, { key: "Enter" });
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    expect(picker).toHaveTextContent("Jan 3, 2031 (79d)");
    expect(mock.mock.calls.at(-1)![0]).toContain("expiry=2031-01-03");
  });

  it("preserves the selected strike while refreshing its quote and payoff in place", async () => {
    vi.useFakeTimers();
    let finish!: (value: Response) => void;
    const response = (p: PutChain) => ({ ok: true, json: async () => p } as Response);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response(payload))
      .mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }))
      .mockImplementation(() => new Promise<Response>(() => {}));
    vi.stubGlobal("fetch", fetchMock);
    const { unmount } = await act(async () => render(<OptionsMonitor {...putMode}/>));
    fireEvent.click(screen.getByRole("button", { name: "Select $480 put" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60_000);
      window.dispatchEvent(new Event("focus"));
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toContain("expiry=2030-11-15");
    expect(screen.getByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
    expect(screen.getByText("$490.00")).toBeInTheDocument();
    await act(async () => {
      finish(response({ ...payload, puts: payload.puts.map(row => row.strike === 480 ? { ...row, bid: 5 } : row) }));
    });
    expect(screen.getByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
    expect(screen.getByText("$500.00", { selector: ".pm-metrics dd" })).toBeInTheDocument();
    expect(screen.getByLabelText("Selected contract quote")).toHaveTextContent("Bid / share$5.00");
    expect(screen.getByRole("slider").getAttribute("aria-valuetext")).toContain("+$500");
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(screen.getByRole("button", { name: "Select $480 put", pressed: true })).toBeVisible();
    const signal = fetchMock.mock.calls.at(-1)![1].signal as AbortSignal;
    unmount();
    expect(signal.aborted).toBe(true);
  });
  it("keeps a missing selected strike unavailable until the user chooses a replacement", async () => {
    let live = payload;
    vi.stubGlobal("fetch", async () => Response.json(live));
    render(<OptionsMonitor {...putMode}/>);
    fireEvent.click(await screen.findByRole("button", {name: "Select $480 put"}));
    live = {...payload, puts: [quote]};
    fireEvent.click(screen.getByRole("button", {name: "Refresh"}));
    expect(await screen.findByText(/Selected strike unavailable/)).toBeVisible();
    expect(screen.queryByRole("slider")).toBeNull();
    fireEvent.click(screen.getByRole("button", {name: "Select $475 put"}));
    expect(screen.getByRole("heading", {name: "QQQ $475 put"})).toBeVisible();
    expect(screen.getByRole("slider")).toBeVisible();
  });

  it("ignores an expired pin when selecting a new default contract", async () => {
    localStorage.setItem("disclosed.qqq.pinned-put.v1", JSON.stringify({
      symbol: "QQQ201120P00480000", strike: 480, expiry: "2020-11-20",
    }));
    install(payload);
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("heading", {name: "QQQ $475 put"})).toBeVisible();
    expect(screen.queryByRole("button", {name: "Open"})).toBeNull();
  });

  it("hides the previous payoff while a different expiration is pending", async () => {
    const alternate = "2030-12-20";
    const initial = { ...payload, expirations: [payload.expiry!, alternate] };
    let resolveChain!: (result: PutChain) => void;
    const pending = new Promise<PutChain>(resolve => { resolveChain = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true, json: async () => url.includes(alternate) ? pending : initial,
    })));
    render(<OptionsMonitor {...putMode}/>);
    await screen.findByRole("slider", { name: "QQQ price at expiration" });
    fireEvent.click(screen.getByRole("combobox", { name: "Expiration" }));
    fireEvent.click(screen.getByRole("option", { name: /Dec 20/ }));
    expect(screen.getByText(/Loading QQQ option chain/)).toBeInTheDocument();
    const expiration = screen.getByRole("combobox", { name: "Expiration" });
    expect(expiration).toHaveTextContent(/Dec 20/);
    expect(expiration).not.toHaveTextContent(/unavailable/i);
    expect(screen.queryByLabelText("Selected contract quote")).not.toBeInTheDocument();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    resolveChain({ ...initial, expiry: alternate, puts: [{ ...quote, symbol: "QQQ301220P00475000", bid: 5 }] });
    const updated = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    expect(updated.getAttribute("aria-valuetext")).toContain("+$500");
    fireEvent.click(screen.getByRole("combobox", { name: "Expiration" }));
    fireEvent.click(screen.getByRole("option", { name: /Nov 15/ }));
    expect(screen.getByRole("slider").getAttribute("aria-valuetext")).toContain("+$490");
    expect(fetch).toHaveBeenCalledTimes(2);
  });
  it("distinguishes delayed quotes and quotes from a prior session", async () => {
    const today = new Date();
    const earlier = new Date(today.getTime() - 2 * 86400_000);
    install({ ...payload, quote_kind: "delayed", quote_as_of: today.toISOString() });
    const first = render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText(/^Delayed bid \/ ask · /)).toBeInTheDocument();
    first.unmount();
    install({ ...payload, quote_kind: "delayed", quote_as_of: earlier.toISOString() });
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText(/^Prior-session bid \/ ask · /)).toBeInTheDocument();
  });
  it("labels closing quotes by session and compares pinned bids only after a newer close", async () => {
    let live: PutChain = { ...payload, quote_kind: "end_of_day", quote_date: "2030-10-16" };
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => live })));
    const first = render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText("End-of-day bid / ask · Oct 16, 2030")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    first.unmount();
    live = { ...live, puts: [{ ...quote, bid: 5 }] };
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText("Pinned bid $4.90 / share · IV 26.0% · Oct 16, 2030 close")).toBeInTheDocument();
    expect(await screen.findByText("End-of-day bid / ask · Oct 16, 2030")).toBeInTheDocument();
    expect(screen.queryByText(/Premium change/)).not.toBeInTheDocument();
    live = { ...live, quote_date: "2030-10-17" };
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Premium change +$10 / contract")).toBeInTheDocument();
  });
  it("keeps a reported ask when bids are missing and distinguishes a trade IV from a quote IV", async () => {
    const partial = { ...quote, bid: null, iv: null, trade_iv_estimate: .21 };
    install({ ...payload, puts: [partial], quote_issue: "The configured data provider rejected its token." });
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText("The configured data provider rejected its token.")).toBeVisible();
    const chain = screen.getByRole("table", { name: /descending strike/ });
    expect(within(chain).queryByRole("columnheader", { name: "Bid" })).not.toBeInTheDocument();
    expect(within(chain).getByRole("columnheader", { name: "Ask" })).toBeInTheDocument();
    expect(within(chain).getByText("trade est.")).toBeInTheDocument();
    expect(screen.getByLabelText("Selected contract quote")).toHaveTextContent("Bid / share—Ask / share$5.10");
    expect(screen.queryByText("Spread / share")).not.toBeInTheDocument();
  });
  it("does not price a crossed chain quote without a historical trade", async () => {
    install({ ...payload, puts: [{ ...quote, ask: 4.5, last_price: null, last_trade_at: null }] });
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByRole("button", {name: "Select $475 put"})).toBeVisible();
    expect(screen.queryByLabelText("Assumed fill")).not.toBeInTheDocument();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
  });
  it("uses a last-trade IV estimate only as trade history when a new quote lacks IV", async () => {
    install({ ...payload, puts: [{ ...quote, iv: null, trade_iv_estimate: .21 }] });
    render(<OptionsMonitor {...putMode} vxn={22}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    expect(screen.getByTitle("Estimated IV at last trade")).toHaveTextContent("21.0% trade est.");
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    expect(screen.getByText("Pinned bid $4.90 / share")).toBeVisible();
  });
  it("distinguishes a historical scenario from a fillable quote", async () => {
    const tradeOnly = { ...payload, quote_setup_required: true,
      puts: [{ ...quote, iv: null, bid: null, ask: null, trade_iv_estimate: 0.24 }] };
    install(tradeOnly);
    render(<OptionsMonitor {...putMode} vxn={24}/>);
    expect(await screen.findByText("Historical last trade")).toBeInTheDocument();
    expect(screen.queryByText(/No two-sided quotes|Connect delayed quotes/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View Nasdaq chain" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /^(Bid|Ask)$/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Selected contract quote")).not.toBeInTheDocument();
    expect(screen.getByText("Scenario credit")).toBeInTheDocument();
    expect(screen.getByText("$460.00", { selector: ".pm-metrics dd" })).toBeVisible();
    expect(screen.getByTitle("Estimated IV at last trade")).toHaveTextContent("24.0% trade est.");
    expect(screen.queryByLabelText("Assumed fill")).not.toBeInTheDocument();
  });
  it.each([
    ["offline", "The option chain is unavailable."],
    ["empty", "No contracts available"],
  ])("recovers from an %s chain through Refresh", async (state, message) => {
    const load = vi.fn();
    if (state === "offline") load.mockRejectedValueOnce(new Error("offline"));
    else load.mockResolvedValueOnce({ ok: true, json: async () => ({ ...payload, puts: [] }) });
    load.mockResolvedValueOnce({ ok: true, json: async () => payload });
    vi.stubGlobal("fetch", load);
    render(<OptionsMonitor {...putMode}/>);
    expect(await screen.findByText(message)).toBeVisible();
    const exchange = screen.getByRole("link", { name: "View Cboe chain" });
    expect(exchange).toBeVisible();
    expect(exchange).toHaveAttribute("href", "https://www.cboe.com/data/quotes/QQQ/options");
    expect(screen.queryByRole("slider", { name: "QQQ price at expiration" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    const chart = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    expect(load.mock.calls.at(-1)![0]).toContain("refresh=true");
    expect(screen.queryByText(message)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Select $475 put", pressed: true })).toBeVisible();
    expect(chart.getAttribute("aria-valuetext")).toContain("+$490");
  });
});
