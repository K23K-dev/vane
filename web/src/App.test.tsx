import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { discoverPayload } from "./test/fixtures";

function response(payload: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(payload),
  } as Response);
}

function installFetch(earnings?: (url: string) => Promise<Response>) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/api/market") return response({indicators: [], sectors: [], warnings: [], as_of: "2026-12-09T21:00:00Z"});
    if (url === "/api/calendar") return response({events: [], warnings: [], fetched_at: "2026-12-09T21:00:00Z"});
    if (earnings && url.startsWith("/api/earnings")) return earnings(url);
    if (url === "/api/earnings") return response({
      events: Array.from({length: 7}, (_, i) => ({
        date: i < 3 ? "2099-01-10" : "2099-01-12", symbol: i === 1 ? "BRK-B" : "TEST" + i, company: "Company " + i,
        exchange: i === 0 ? "NASDAQ" : i === 1 ? "NYSE" : null,
        session: i === 0 ? "Before open" : "After close", status: i === 0 ? "Confirmed" : "Estimated",
        source_url: "https://example.com/earnings/" + i,
      })), fetched_at: new Date().toISOString(), end_date: "2099-01-31", warnings: [],
    });
    if (url.startsWith("/api/discover")) {
      const side = new URL(url, "http://localhost").searchParams.get("side");
      return response({
        ...discoverPayload,
        items: side === "both"
          ? discoverPayload.items
          : discoverPayload.items.filter((item) => item.side === side),
      });
    }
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

describe("Disclosed", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  beforeEach(() => {
    window.history.replaceState({}, "", "/?view=discover");
    vi.restoreAllMocks();
  });

  it("opens a real Discover view with global navigation and grouped disclosures", async () => {
    installFetch();
    render(<App />);

    expect(screen.getByRole("link", { name: /Disclosed.*open Market overview/ })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Discover" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("link", { name: "Research" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Insider activity" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /^Cluster purchase · 2 insiders by Casey Taylor at LITE/i })).toBeInTheDocument();
    expect(screen.getByText("3 transactions · 25,000 shares · avg $50.00")).toBeInTheDocument();
    expect(screen.getByText("Aug 5, 2026 – Aug 7, 2026")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Search ticker or company" })).not.toBeInTheDocument();
  });

  it("opens Market by default and keeps Discover reachable by direct link", async () => {
    window.history.replaceState({}, "", "/");
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);
    expect(screen.getByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(screen.getByRole("link", {name: "Put monitor"})).toHaveAttribute("href", "/?view=puts");
    expect(fetchMock).toHaveBeenCalledWith("/api/market", expect.anything());
    await user.click(screen.getByRole("link", {name: "Discover"}));
    expect(window.location.search).toBe("?view=discover");
    expect(await screen.findByRole("link", {name: /^Cluster purchase/i})).toBeInTheDocument();
  });

  it("loads earnings when the tab opens and shows each day's reports together", async () => {
    window.history.replaceState({}, "", "/");
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);
    const nav = within(screen.getByRole("navigation", { name: "Primary navigation" }));
    const earnings = nav.getByRole("link", { name: /^Earnings/i });
    expect(earnings).toHaveAttribute("href", "/?view=earnings");
    expect(screen.queryByRole("heading", { name: "Earnings calendar" })).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith("/api/earnings", expect.anything());

    await user.click(earnings);
    expect(window.location.search).toBe("?view=earnings");
    expect(earnings).toHaveAttribute("aria-current", "page");
    const main = within(screen.getByRole("main"));
    expect(await main.findByRole("heading", { name: "Earnings calendar", level: 1 })).toBeVisible();
    const first = await main.findByRole("link", { name: /TEST0/ });
    expect(first).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=NASDAQ%3ATEST0");
    expect(first).toHaveAttribute("target", "_blank");
    const reports = main.getAllByRole("link");
    expect(reports.map(link => link.getAttribute("href"))).toEqual(
      ["NASDAQ%3ATEST0", "NYSE%3ABRK.B", "TEST2", "TEST3", "TEST4", "TEST5", "TEST6"]
        .map(symbol => "https://www.tradingview.com/chart/?symbol=" + symbol),
    );
    expect(main.getByText("Company 6")).toBeVisible();
    expect(main.getByText("Confirmed")).toBeVisible();
    expect(main.getAllByText("Estimated")).toHaveLength(6);
    expect(main.getByText("Before open")).toBeVisible();
    expect(main.getAllByText("After close").length).toBeGreaterThan(0);
    const groups = main.getAllByRole("region");
    expect(groups.map(group => within(group).getByRole("time").getAttribute("datetime"))).toEqual([
      "2099-01-10", "2099-01-12",
    ]);
    expect(groups.map(group => within(group).getAllByRole("link").length)).toEqual([3, 4]);
    expect(main.queryByRole("button", { name: /(?:Previous|Next) earnings/i })).not.toBeInTheDocument();

    await user.click(nav.getByRole("link", { name: "Market" }));
    const callsOnExit = fetchMock.mock.calls.filter(([url]) => url === "/api/earnings").length;
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 5 * 60_000);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/earnings")).toHaveLength(callsOnExit);
  });

  it.each(["/?view=earnings", "/#earnings"])("opens the standalone calendar from bookmark %s", async url => {
    window.history.replaceState({}, "", url);
    const fetchMock = installFetch();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Earnings calendar", level: 1 })).toBeVisible();
    expect(await screen.findByRole("link", { name: /TEST0/ })).toBeVisible();
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/?view=earnings");
    expect(fetchMock).not.toHaveBeenCalledWith("/api/market", expect.anything());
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
    await user.click(nav.getByRole("link", {name: "Earnings"}));
    expect(await screen.findByText("FIRST Corporation")).toBeVisible();
    await user.click(nav.getByRole("link", {name: "Market"}));
    expect(screen.queryByText("FIRST Corporation")).not.toBeInTheDocument();
    expect(earnings.mock.calls).toEqual([["/api/earnings"]]);
    await user.click(nav.getByRole("link", {name: "Earnings"}));
    expect(earnings.mock.calls).toEqual([["/api/earnings"], ["/api/earnings"]]);
    expect(screen.getByText("FIRST Corporation")).toBeVisible();
    await act(async () => { finish(await response(earningsReport("NEXT"))); });
    expect(await screen.findByText("NEXT Corporation")).toBeVisible();
    expect(screen.queryByText("FIRST Corporation")).not.toBeInTheDocument();
  });

  it("shows a stale earnings response while waiting once for its replacement", async () => {
    window.history.replaceState({}, "", "/?view=earnings");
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
    try {
      window.history.replaceState({}, "", "/");
      let closeDate = "2026-12-08";
      let dailyReturn = 1;
      const fetchMock = vi.fn((input: RequestInfo | URL) => {
        if (String(input) === "/api/market") return response({
          indicators: [], warnings: [], as_of: closeDate,
          sectors: [{ ticker: "XLK", name: "Technology", as_of: closeDate, day_pct: dailyReturn, month_pct: 2, ytd_pct: 3 }],
        });
        return response({events: [], warnings: []});
      });
      vi.stubGlobal("fetch", fetchMock);
      await act(async () => { render(<App />); });
      expect(screen.getByText("+1.00%")).toBeInTheDocument();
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
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  });

  it("requests each chronological side view from the Discover controls", async () => {
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("link", { name: /^Cluster purchase/i });

    await user.click(screen.getByRole("button", { name: "Sales" }));

    expect(await screen.findByRole("link", { name: /^Sale by Jordan Lee at RDDT/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Cluster purchase/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/discover?side=sale&sort=latest",
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
    expect(screen.queryByRole("button", { name: "Largest" })).not.toBeInTheDocument();
  });

  it("keeps the current filings visible during catch-up and cancels pending refreshes on exit", async () => {
    vi.useFakeTimers();
    try {
      let finish!: (value: Response) => void;
      const fetchMock = vi.fn()
        .mockImplementationOnce(() => response(discoverPayload))
        .mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }))
        .mockImplementation(() => new Promise<Response>(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      const { unmount } = await act(async () => render(<App/>));
      expect(screen.getByText("Casey Taylor")).toBeInTheDocument();
      const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      await act(async () => { await vi.advanceTimersByTimeAsync(10 * 60_000); window.dispatchEvent(new Event("focus")); });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      visibility.mockReturnValue("visible");
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        window.dispatchEvent(new Event("focus"));
        await vi.advanceTimersByTimeAsync(5 * 60_000);
      });
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(screen.getByText("Casey Taylor")).toBeInTheDocument();
      await act(async () => { finish(await response({ ...discoverPayload, items: [] })); });
      expect(screen.getByText("No disclosures match this view.")).toBeInTheDocument();
      await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
      const signal = fetchMock.mock.calls.at(-1)![1].signal as AbortSignal;
      unmount();
      expect(signal.aborted).toBe(true);
    } finally {
      cleanup();
      vi.useRealTimers();
      vi.restoreAllMocks();
    }
  });

  it("returns to Market from Discover via the brand", async () => {
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("link", {name: /Disclosed.*open Market overview/}));
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
  });

  it.each(["/?view=research", "/?ticker=AAPL"])("opens retired bookmark %s on Market", async url => {
    const fetchMock = installFetch();
    window.history.replaceState({}, "", url);
    render(<App />);
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/api/chart"), expect.anything());
  });

  it("syncs navigation when a legacy ticker URL appears in browser history", async () => {
    installFetch();
    render(<App />);
    await screen.findByRole("link", {name: /^Cluster purchase/i});
    act(() => {
      window.history.pushState({}, "", "/?ticker=AAPL");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("shows directed Discover loading, empty, and error states", async () => {
    let finishDiscover!: (value: Response) => void;
    const pendingDiscover = new Promise<Response>((resolve) => {
      finishDiscover = resolve;
    });
    const fetchMock = vi.fn(() => pendingDiscover);
    vi.stubGlobal("fetch", fetchMock);
    const { unmount } = render(<App />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading market activity");
    finishDiscover(await response({ ...discoverPayload, items: [] }));
    expect(await screen.findByRole("heading", { name: "No disclosures match this view." })).toBeInTheDocument();

    unmount();
    vi.stubGlobal("fetch", vi.fn(() => response({ detail: "SEC feed timed out" }, 503)));
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Market activity could not be loaded.");
    expect(screen.getByRole("alert")).toHaveTextContent("SEC feed timed out");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
