import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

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

describe("Disclosed", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("opens Market by default with navigation to the put monitor and earnings", async () => {
    const fetchMock = installFetch();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Market overview" })).toBeVisible();
    const nav = within(screen.getByRole("navigation", { name: "Primary navigation" }));
    expect(nav.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual([
      "/", "/?view=puts", "/?view=earnings",
    ]);
    expect(fetchMock).toHaveBeenCalledWith("/api/market", expect.anything());
  });

  it("opens a monthly earnings calendar and selects reports across the new year", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2098-12-30T15:00:00Z"));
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
    const december = within(main.getByRole("table", { name: "December 2098 earnings calendar" }));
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

    await user.click(main.getByRole("button", { name: "Next month" }));
    const january = within(main.getByRole("table", { name: "January 2099 earnings calendar" }));
    expect(main.getByRole("button", { name: "Next month" })).toBeDisabled();
    expect(january.getByRole("button", { name: /January 29, 2099/i })).toBeDisabled();
    await user.click(january.getByRole("button", { name: /January 12, 2099, 4 reports/i }));
    const januaryReports = within(main.getByRole("region", { name: /January 12, 2099/ }));
    expect(januaryReports.getAllByRole("link")).toHaveLength(4);
    expect(januaryReports.getByRole("link", { name: /Company 6/ })).toHaveAttribute("href", "https://www.tradingview.com/chart/?symbol=TEST6");
    expect(main.queryByRole("link", { name: /TEST0/ })).not.toBeInTheDocument();
    await user.click(main.getByRole("button", { name: "Today" }));
    expect(main.getByRole("table", { name: "December 2098 earnings calendar" })).toBeVisible();
    expect(main.getByRole("button", { name: /December 30, 2098, 0 reports/i })).toHaveAttribute("aria-pressed", "true");
    expect(within(main.getByRole("region", { name: /December 30, 2098/ })).queryByRole("link")).not.toBeInTheDocument();
    await user.click(main.getByRole("button", { name: /December 31, 2098, 3 reports/i }));
    await user.keyboard("{ArrowRight}");
    expect(main.getByRole("button", { name: /January 1, 2099, 0 reports/i })).toHaveAttribute("aria-pressed", "true");
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/earnings")).toHaveLength(1);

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

  it("returns to Market from Earnings via the brand", async () => {
    window.history.replaceState({}, "", "/?view=earnings");
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("link", {name: /Disclosed.*open Market overview/}));
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
  });

  it.each(["/?view=research", "/?view=discover", "/?ticker=AAPL"])("opens retired bookmark %s on Market", async url => {
    const fetchMock = installFetch();
    window.history.replaceState({}, "", url);
    render(<App />);
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe("/");
    expect(fetchMock.mock.calls.map(([url]) => url).sort()).toEqual(["/api/calendar", "/api/market"]);
  });

  it("syncs navigation when a legacy ticker URL appears in browser history", async () => {
    window.history.replaceState({}, "", "/?view=earnings");
    installFetch();
    render(<App />);
    await screen.findByRole("heading", {name: "Earnings calendar"});
    act(() => {
      window.history.pushState({}, "", "/?ticker=AAPL");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(await screen.findByRole("heading", {name: "Market overview"})).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });
});
