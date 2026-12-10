import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PutMonitor from "./PutMonitor";
import { americanPut, daysToExpiration, expiryPnl, selectStrike, twoSided, type PutChain, type PutQuote } from "../lib/puts";

const quote: PutQuote = {
  symbol: "QQQ301115P00475000", strike: 475, bid: 4.9, ask: 5.1, last_price: 4.6, iv: 0.26,
  last_trade_at: "2030-10-16T15:00:00Z", delta: null, open_interest: 20, volume: 5,
};
const payload: PutChain = {
  ticker: "QQQ", spot: 500, spot_as_of: "2030-10-16T20:00:00Z", quote_as_of: null,
  fetched_at: "2030-10-16T21:00:00Z", source: "Test source", expiry: "2030-11-15",
  expirations: ["2030-11-15"], puts: [quote, { ...quote, strike: 480, symbol: "QQQ301115P00480000" }], dte: 30, warnings: [],
};

const install = (data: PutChain) => vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => data })));
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
beforeEach(() => localStorage.clear());

describe("QQQ put decisions", () => {
  it("selects a usable comparison quote near 5% OTM and detects crossed markets", () => {
    expect(twoSided({ bid: 0, ask: 4 })).toBe(false);
    expect(twoSided({ bid: 5, ask: 4 })).toBe(false);
    expect(selectStrike([{ ...quote, bid: 0, strike: 474 }, quote], 500, null)).toBe(quote);
    expect(expiryPnl(475, 4.90, 450)).toBeCloseTo(-2010);
    expect(daysToExpiration("2030-11-15", "2030-11-16")).toBeNull();
  });
  it("recovers a historical trade's price in the same American tree as the IV solver", () => {
    expect(americanPut(648.570007, 621, 30.050706, 31.392, 0.04247000217, 0.0027242086)).toBeCloseTo(11, 2);
    expect(americanPut(500, 475, 0, 26, 0.04, 0.006)).toBeNull();
  });
  it("explores expiration prices and contract profit or loss directly on the chart", async () => {
    install(payload);
    render(<PutMonitor/>);
    const chart = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    expect(screen.queryByRole("columnheader", { name: "QQQ move" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Max loss at \$0/i)).not.toBeInTheDocument();
    expect(chart).toHaveAttribute("tabindex", "0");

    fireEvent.keyDown(chart, { key: "Home" });
    const minimum = Number(chart.getAttribute("aria-valuemin"));
    expect(Number(chart.getAttribute("aria-valuenow"))).toBe(minimum);
    const loss = expiryPnl(475, 4.9, minimum);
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
    render(<PutMonitor/>);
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
    const first = render(<PutMonitor vxn={{ value: 22, asOf: "2030-10-16" }}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    const header = first.container.querySelector(".pm-header")!;
    expect(header).toHaveTextContent("QQQ share price$500.00");
    expect(header).toHaveTextContent("VXN · 30-day index volatility22.00");
    expect(header).not.toHaveTextContent("2030");
    expect(screen.getByText("Quote details").closest("details")).not.toHaveAttribute("open");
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
    expect(screen.queryByRole("region", { name: /calendar|events through expiration/i })).not.toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.every(([url]) => !String(url).includes("/api/calendar"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    first.unmount();
    render(<PutMonitor/>);
    expect(await screen.findByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pinned", pressed: true })).toBeInTheDocument();
    expect(screen.getByText("Pinned bid $4.90 / share · IV 26.0%")).toBeInTheDocument();
    expect(screen.queryByText(/Quote time unavailable · saved/)).not.toBeInTheDocument();
  });
  it("compares a pinned premium only against a newer observation of the same price type", async () => {
    const traded = { ...quote, bid: null, ask: null, iv: null, last_price: 4.6, trade_iv_estimate: 0.23 };
    let live = { ...payload, puts: [traded] } as PutChain;
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => live })));
    render(<PutMonitor/>);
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
  it("reopens a pin saved without quote history", async () => {
    localStorage.setItem("disclosed.qqq.pinned-put.v1", JSON.stringify({ symbol: quote.symbol, strike: quote.strike, expiry: payload.expiry }));
    install(payload);
    render(<PutMonitor/>);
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
    render(<PutMonitor/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    const picker = screen.getByRole("combobox", { name: "Expiration" });
    fireEvent.keyDown(picker, { key: "ArrowDown" });
    const list = screen.getByRole("listbox");
    expect(list.parentElement).toBe(document.body);
    expect(within(list).getByRole("option", { name: "Nov 15 (30d)" })).toHaveAttribute("aria-selected", "true");
    expect(within(list).getByRole("option", { name: "Oct 16 (0d)" })).toBeVisible();
    expect(document.querySelector(".pm-contract-head p")).toBeNull();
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
  it("imports the Cboe file as bytes, retains the displayed expiration, and shows server validation failures", async () => {
    const file = new File(["QQQ chain sample"], "QQQ_quotedata.csv", { type: "text/csv" });
    let valid = true;
    const mock = vi.fn(async (url: string) => {
      if (url.endsWith("/import")) return { ok: valid, json: async () => valid
        ? { ...payload, expirations: [payload.expiry!, "2030-12-20"], expiry: "2030-12-20" }
        : { detail: "Choose a QQQ quote file." } };
      return { ok: true, json: async () => payload };
    });
    vi.stubGlobal("fetch", mock);
    render(<PutMonitor/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    expect(screen.getByRole("link", { name: "View Cboe chain" })).toHaveAttribute("href", "https://www.cboe.com/data/quotes/QQQ/options");
    const input = screen.getByLabelText("QQQ option chain CSV");
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText("CSV imported.")).toBeVisible();
    expect(mock).toHaveBeenCalledWith("/api/puts/QQQ/import", expect.objectContaining({
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
    }));
    expect(mock.mock.calls.at(-1)![0]).toContain("expiry=2030-11-15");
    expect(mock.mock.calls.at(-1)![0]).toContain("source=csv");
    valid = false;
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText("Choose a QQQ quote file.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(mock.mock.calls.at(-1)![0]).not.toContain("source=csv");
  });
  it("uses the visitor's file for each hosted expiration and returns to the public chain on refresh", async () => {
    const file = new File(["private quote table"], "quotes.csv");
    const alternate = "2030-12-20";
    const publicChain = { ...payload, import_scope: "browser", quote_setup_required: true,
      puts: [{ ...quote, bid: null, ask: null, iv: null }] };
    const mock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/import")) {
        expect(init?.method).toBe("POST");
        expect(init?.body).toBe(file);
        const selecting = new URL(url, "http://localhost").searchParams.has("expiry");
        return { ok: true, json: async () => ({ ...payload, source: "Cboe CSV", import_scope: "browser",
          fetched_at: new Date().toISOString(), expirations: [payload.expiry, alternate],
          expiry: selecting ? alternate : payload.expiry, puts: [{ ...quote, bid: selecting ? 3.21 : 4.32 }],
        }) };
      }
      return { ok: true, json: async () => publicChain };
    });
    vi.stubGlobal("fetch", mock);
    render(<PutMonitor/>);
    await screen.findByText("No two-sided quotes for this expiration");
    expect(screen.queryByText("Connect delayed quotes")).not.toBeInTheDocument();
    expect(screen.queryByText("OPC_API_KEY")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("QQQ option chain CSV"), { target: { files: [file] } });
    expect(await screen.findByText("$4.32", {selector: ".pm-selected-quote dd"})).toBeVisible();
    fireEvent.click(screen.getByRole("combobox", {name: "Expiration"}));
    fireEvent.click(screen.getByRole("option", {name: /Dec 20/}));
    expect(await screen.findByText("$3.21", {selector: ".pm-selected-quote dd"})).toBeVisible();
    expect(mock.mock.calls.map(([url]) => url)).toEqual([
      "/api/puts/QQQ", "/api/puts/QQQ/import", "/api/puts/QQQ/import?expiry=" + alternate,
    ]);
    fireEvent.click(screen.getByRole("button", {name: "Refresh"}));
    expect(await screen.findByText("No two-sided quotes for this expiration")).toBeVisible();
    const [url, init] = mock.mock.calls.at(-1)!;
    expect(url).toBe("/api/puts/QQQ?expiry=" + alternate + "&refresh=true");
    expect(init?.body).toBeUndefined();
  });
  it("refreshes the displayed expiration in place and preserves the selected strike and manual quote", async () => {
    vi.useFakeTimers();
    try {
      let finish!: (value: Response) => void;
      const response = (p: PutChain) => ({ ok: true, json: async () => p } as Response);
      const fetchMock = vi.fn()
        .mockResolvedValueOnce(response(payload))
        .mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }))
        .mockImplementation(() => new Promise<Response>(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      const { unmount } = await act(async () => render(<PutMonitor/>));
      fireEvent.click(screen.getByRole("button", { name: "Select $480 put" }));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5 * 60_000);
        window.dispatchEvent(new Event("focus"));
      });
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(fetchMock.mock.calls[1][0]).toContain("expiry=2030-11-15");
      expect(screen.getByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
      expect(screen.getByText("$490.00")).toBeInTheDocument();
      await act(async () => { finish(response({ ...payload, puts: payload.puts.map(row => ({ ...row, bid: 5 })) })); });
      expect(screen.getByRole("heading", { name: "QQQ $480 put" })).toBeInTheDocument();
      expect(screen.getByText("$500.00", { selector: ".pm-metrics dd" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Enter a quote" }));
      const input = screen.getByLabelText("Bid per share ($)");
      fireEvent.change(input, { target: { value: "2.23" } });
      await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
      expect(input).toHaveValue(2.23);
      const signal = fetchMock.mock.calls.at(-1)![1].signal as AbortSignal;
      unmount();
      expect(signal.aborted).toBe(true);
    } finally { cleanup(); vi.useRealTimers(); }
  });
  it.each(["end_of_day", "delayed"])("values %s IV using the underlying and remaining time at that quote", async quoteKind => {
    const closing = { ...payload, quote_kind: quoteKind, quote_date: "2030-10-16",
      quote_as_of: payload.spot_as_of, quote_dte: 30.375, dte: 2 };
    install(closing);
    const { unmount } = render(<PutMonitor vxn={{ value: 22, asOf: "2030-10-16" }}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    const ivPrice = americanPut(500, 475, 30.375, 26, 0.04, 0.006)!;
    const refPrice = americanPut(500, 475, 30.375, 22, 0.04, 0.006)!;
    expect(document.querySelector(".pm-vol-head strong")).toHaveTextContent("+$" + Math.round(100 * (ivPrice - refPrice)));
    unmount();
    install({ ...closing, spot_as_of: "2030-10-16T19:00:00Z" });
    render(<PutMonitor vxn={{ value: 22, asOf: "2030-10-16" }}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    expect(document.querySelector(".pm-vol-head strong")).toHaveTextContent("—");
  });
  it("distinguishes delayed quotes and quotes from a prior session", async () => {
    const today = new Date();
    const earlier = new Date(today.getTime() - 2 * 86400_000);
    install({ ...payload, quote_kind: "delayed", quote_as_of: today.toISOString() });
    const first = render(<PutMonitor/>);
    expect(await screen.findByText(/^Delayed bid \/ ask · /)).toBeInTheDocument();
    first.unmount();
    install({ ...payload, quote_kind: "delayed", quote_as_of: earlier.toISOString() });
    render(<PutMonitor/>);
    expect(await screen.findByText(/^Prior-session bid \/ ask · /)).toBeInTheDocument();
  });
  it("labels closing quotes by session and compares pinned bids only after a newer close", async () => {
    let live: PutChain = { ...payload, quote_kind: "end_of_day", quote_date: "2030-10-16" };
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => live })));
    const first = render(<PutMonitor/>);
    expect(await screen.findByText("End-of-day bid / ask · Oct 16, 2030")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pin contract" }));
    first.unmount();
    live = { ...live, puts: [{ ...quote, bid: 5 }] };
    render(<PutMonitor/>);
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
    render(<PutMonitor/>);
    expect(await screen.findByText("No two-sided quotes for this expiration")).toBeInTheDocument();
    expect(screen.getByText("The configured data provider rejected its token.")).toBeVisible();
    const chain = screen.getByRole("table", { name: /descending strike/ });
    expect(within(chain).queryByRole("columnheader", { name: "Bid" })).not.toBeInTheDocument();
    expect(within(chain).getByRole("columnheader", { name: "Ask" })).toBeInTheDocument();
    expect(within(chain).getByText("trade est.")).toBeInTheDocument();
    expect(screen.getByLabelText("Selected contract quote")).toHaveTextContent("Bid / share—Ask / share$5.10");
    expect(screen.queryByText("Spread / share")).not.toBeInTheDocument();
  });
  it("uses a last-trade IV estimate only as trade history when a new quote lacks IV", async () => {
    install({ ...payload, puts: [{ ...quote, iv: null, trade_iv_estimate: .21 }] });
    render(<PutMonitor vxn={{ value: 22, asOf: "2030-10-16" }}/>);
    await screen.findByRole("heading", { name: "QQQ $475 put" });
    expect(screen.getByLabelText("Provider contract IV (%)")).toHaveValue(null);
    expect(screen.getByText("trade est.")).toBeInTheDocument();
    expect(document.querySelector(".pm-vol-head strong")).toHaveTextContent("—");
  });
  it("distinguishes a historical scenario from a fillable quote", async () => {
    install({ ...payload, puts: [{ ...quote, iv: null, bid: null, ask: null, trade_iv_estimate: 0.24, trade_spot: 500, trade_dte: 31, trade_rate: .04, trade_dividend: .006 }] });
    render(<PutMonitor vxn={{ value: 24, asOf: "2030-10-16" }}/>);
    expect(await screen.findByText("Historical last trade")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View Nasdaq chain" })).toHaveAttribute("href", "https://www.nasdaq.com/market-activity/etf/qqq/option-chain");
    expect(screen.queryByRole("columnheader", { name: /^(Bid|Ask)$/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Selected contract quote")).not.toBeInTheDocument();
    expect(screen.getByText("Scenario credit")).toBeInTheDocument();
    expect(screen.getByText("$0", { selector: ".pm-vol-head strong" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Estimated IV at last trade (%)"), { target: { value: "" } });
    expect(screen.getByLabelText("Scenario IV (%)")).toHaveValue(null);
    fireEvent.change(screen.getByLabelText("Scenario IV (%)"), { target: { value: "24" } });
    expect(screen.getByText("$0", { selector: ".pm-vol-head strong" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Assumed fill")).not.toBeInTheDocument();
  });
  it("supports a real manual quote when the provider is unavailable, rejecting crossed bid/ask", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    render(<PutMonitor/>);
    await screen.findByText("The option chain is unavailable.");
    fireEvent.click(screen.getByRole("button", { name: "Enter a quote" }));
    const entry = within(screen.getByRole("region", { name: "Choose a QQQ put" }));
    for (const [label, value] of [["QQQ share price ($)", "500"], ["Strike price ($)", "475"], ["Expiration", "2030-11-15"], ["Bid per share ($)", "4.90"], ["Ask per share ($)", "4.50"]]) {
      fireEvent.change(entry.getByLabelText(label), { target: { value } });
    }
    expect(screen.getByRole("alert")).toHaveTextContent("Ask must be at least the bid.");
    expect(screen.queryByRole("slider", { name: "QQQ price at expiration" })).not.toBeInTheDocument();
    fireEvent.change(entry.getByLabelText("Ask per share ($)"), { target: { value: "5.10" } });
    const chart = await screen.findByRole("slider", { name: "QQQ price at expiration" });
    fireEvent.keyDown(chart, { key: "End" });
    expect(chart.getAttribute("aria-valuetext")).toContain("+$490");
  });
});
