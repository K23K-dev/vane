import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { InsiderEvent } from "./lib/api";
import { chartPayload, discoverPayload, searchPayload } from "./test/fixtures";

vi.mock("./components/PriceChart", () => ({
  default: ({
    events,
    focusDate,
    focusRequestId,
    selectedEventIds,
    onInspect,
  }: {
    events: InsiderEvent[];
    focusDate?: string;
    focusRequestId?: number;
    selectedEventIds?: string[];
    onInspect: (events: InsiderEvent[]) => void;
  }) => (
    <div
      data-testid="price-chart"
      data-event-count={events.length}
      data-focus-date={focusDate ?? ""}
      data-focus-request-id={focusRequestId ?? 0}
      data-selected-event-ids={(selectedEventIds ?? []).join(",")}
    >
      <button type="button" onClick={() => onInspect(events)}>Inspect chart marker</button>
    </div>
  ),
}));

function response(payload: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(payload),
  } as Response);
}

function installFetch(chart: unknown = chartPayload) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith("/api/discover")) {
      const side = new URL(url, "http://localhost").searchParams.get("side");
      return response({
        ...discoverPayload,
        items: side === "both"
          ? discoverPayload.items
          : discoverPayload.items.filter((item) => item.side === side),
      });
    }
    if (url.startsWith("/api/search")) return response(searchPayload);
    if (url.startsWith("/api/chart/AAPL")) return response(chart);
    if (url.startsWith("/api/chart/LITE")) return response({
      ...chartPayload,
      ticker: "LITE",
      company_name: "Lumentum Holdings Inc.",
      cik: "0001633978",
    });
    return response({ detail: "Not found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function searchAndLoad() {
  const user = userEvent.setup();
  render(<App />);
  const search = screen.getByRole("combobox", { name: "Search ticker or company" });
  await user.type(search, "aap");
  const option = await screen.findByRole("option", { name: /AAPL.*Apple Inc/i });
  await user.click(option);
  await screen.findByRole("heading", { name: "Apple Inc." });
  return user;
}

describe("Disclosed", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("opens a real Discover view with global navigation and grouped disclosures", async () => {
    installFetch();
    render(<App />);

    expect(screen.getByRole("link", { name: "Disclosed — open Discover" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Discover" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Research" })).toHaveAttribute("href", "/?view=research");
    expect(screen.getByRole("heading", { name: "Insider activity, as it becomes public." })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /^Cluster purchase · 2 insiders by Casey Taylor at LITE/i })).toBeInTheDocument();
    expect(screen.getByText("3 transactions · 25,000 shares · avg $50.00")).toBeInTheDocument();
    expect(screen.getByText("Aug 5, 2026 – Aug 7, 2026")).toBeInTheDocument();
    expect(screen.getAllByRole("combobox", { name: "Search ticker or company" })).toHaveLength(1);
    expect(document.querySelectorAll("#ticker-search-input")).toHaveLength(1);
  });

  it("opens the existing research desk from a disclosure row", async () => {
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: /^Cluster purchase · 2 insiders by Casey Taylor at LITE/i }));

    expect(await screen.findByRole("heading", { name: "Lumentum Holdings Inc." })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/chart/LITE?range=5y", expect.any(Object));
    expect(screen.getByRole("combobox", { name: "Search ticker or company" })).toHaveValue("LITE");
    expect(screen.getByRole("link", { name: "Research" })).toHaveAttribute("aria-current", "page");
    expect(window.location.search).toBe("?ticker=LITE");
  });

  it("opens the empty Research entry point and keeps one global search", async () => {
    installFetch();
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("link", { name: "Research" }));

    expect(screen.getByRole("link", { name: "Research" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("heading", { name: "See when insider trades became public." })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How a trade reaches the chart" })).toBeInTheDocument();
    expect(screen.getAllByRole("combobox", { name: "Search ticker or company" })).toHaveLength(1);
    expect(window.location.search).toBe("?view=research");
  });

  it("requests each chronological side view from the Discover controls", async () => {
    const fetchMock = installFetch();
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("button", { name: /^Cluster purchase/i });

    await user.click(screen.getByRole("button", { name: "Sales" }));

    expect(await screen.findByRole("button", { name: /^Sale by Jordan Lee at RDDT/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Cluster purchase/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/discover?side=sale&sort=latest",
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
    expect(screen.queryByRole("button", { name: "Largest" })).not.toBeInTheDocument();
  });

  it("searches for an issuer and loads its research desk", async () => {
    const fetchMock = installFetch();
    await searchAndLoad();

    expect(fetchMock).toHaveBeenCalledWith("/api/search?q=aap", expect.objectContaining({ headers: { Accept: "application/json" } }));
    expect(fetchMock).toHaveBeenCalledWith("/api/chart/AAPL?range=5y", expect.objectContaining({ headers: { Accept: "application/json" } }));
    expect(screen.queryByRole("button", { name: "1Y" })).not.toBeInTheDocument();
    expect(screen.queryByText("Five years of insider activity")).not.toBeInTheDocument();
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-event-count", "2");

    const instrument = screen.getByRole("region", { name: "Apple Inc." });
    expect(within(instrument).getByText("AAPL")).toBeInTheDocument();
    expect(within(instrument).getByText("NASDAQ")).toBeInTheDocument();
    expect(within(instrument).queryByText("$218.00")).not.toBeInTheDocument();
    expect(within(instrument).queryByText("Form 4 activity")).not.toBeInTheDocument();
  });

  it("applies the exact Purchases, Sales, and Both filters to chart and disclosure index", async () => {
    installFetch();
    const user = await searchAndLoad();
    const purchases = screen.getByRole("button", { name: "Purchases" });
    const sales = screen.getByRole("button", { name: "Sales" });
    const both = screen.getByRole("button", { name: "Both" });

    expect(both).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /^Purchase by Alex Morgan/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Sale by Jordan Lee/i })).toBeInTheDocument();

    await user.click(purchases);
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-event-count", "1");
    expect(screen.getByRole("button", { name: /^Purchase by Alex Morgan/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Sale by Jordan Lee/i })).not.toBeInTheDocument();

    await user.click(sales);
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-event-count", "1");
    expect(screen.queryByRole("button", { name: /^Purchase by Alex Morgan/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Sale by Jordan Lee/i })).toBeInTheDocument();

    await user.click(both);
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-event-count", "2");
    expect(screen.getByRole("button", { name: /^Purchase by Alex Morgan/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Sale by Jordan Lee/i })).toBeInTheDocument();
  });

  it("opens complete event details from the disclosure index", async () => {
    installFetch();
    const user = await searchAndLoad();
    await user.click(screen.getByRole("button", { name: /^Purchase by Alex Morgan/i }));

    const detail = screen.getByRole("complementary");
    expect(within(detail).getByRole("heading", { name: "Alex Morgan" })).toBeInTheDocument();
    expect(within(detail).queryByText("Selected disclosure")).not.toBeInTheDocument();
    expect(within(detail).queryByText("Market marker uses the first available session after public filing.")).not.toBeInTheDocument();
    expect(within(detail).getByText("$425,000")).toBeInTheDocument();
    expect(within(detail).getByText("2 calendar days")).toBeInTheDocument();
    expect(within(detail).queryByText("Accession no.")).not.toBeInTheDocument();
    expect(within(detail).queryByText(/^Filing$/)).not.toBeInTheDocument();
    expect(within(detail).queryByRole("link", { name: /Open SEC filing/i })).not.toBeInTheDocument();
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-focus-date", "2026-08-07");
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-focus-request-id", "1");
  });

  it("keeps disclosure index, chart focus, and dossier on one selected event", async () => {
    installFetch();
    const user = await searchAndLoad();
    const sale = screen.getByRole("button", { name: /^Sale by Jordan Lee/i });

    await user.click(sale);

    expect(sale).toHaveAttribute("aria-current", "true");
    const dossier = within(screen.getByRole("complementary"));
    expect(dossier.getByRole("heading", { name: "Jordan Lee" })).toBeInTheDocument();
    expect(dossier.queryByText("Held by family trust")).not.toBeInTheDocument();
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-focus-date", "2026-08-06");
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-selected-event-ids", "sale-1");
  });

  it("pages chart clusters by insider and summarizes that insider's shown rows", async () => {
    const sale = chartPayload.events[1];
    installFetch({
      ...chartPayload,
      total_event_count: 3,
      events: [
        { ...sale, id: "jordan-1", owner_keys: ["0001"], shares: 10, price: 100, value: 1_000 },
        { ...sale, id: "jordan-2", owner_keys: ["0001"], shares: 20, price: 100, value: 2_000 },
        { ...sale, id: "casey-1", owner_keys: ["0002"], insider_name: "Casey Doe", shares: 5, price: 120, value: 600 },
      ],
    });
    const user = await searchAndLoad();

    await user.click(screen.getByRole("button", { name: "Inspect chart marker" }));

    const detail = screen.getByRole("complementary");
    expect(within(detail).getByText("1 of 2")).toBeInTheDocument();
    expect(within(detail).getByText("Cluster sale \u00b7 2 insiders")).toBeInTheDocument();
    expect(within(detail).getByRole("heading", { name: "Jordan Lee" })).toBeInTheDocument();
    expect(within(detail).getByText("$3,000")).toBeInTheDocument();
    expect(within(detail).getByText("30")).toBeInTheDocument();
    expect(within(detail).getByText("2")).toBeInTheDocument();
    expect(
      screen.getByTestId("price-chart").getAttribute("data-selected-event-ids")?.split(",").sort(),
    ).toEqual(["jordan-1", "jordan-2"]);

    await user.click(within(detail).getByRole("button", { name: "Next insider" }));
    expect(within(detail).getByRole("heading", { name: "Casey Doe" })).toBeInTheDocument();
    expect(within(detail).getByText("Cluster sale \u00b7 2 insiders")).toBeInTheDocument();
    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-selected-event-ids", "casey-1");
  });

  it("keeps the price chart useful when no qualifying insider events exist", async () => {
    installFetch({ ...chartPayload, events: [] });
    await searchAndLoad();

    expect(screen.getByTestId("price-chart")).toHaveAttribute("data-event-count", "0");
    expect(screen.getByText("No chartable Form 4 purchases or sales in the past five years.")).toBeInTheDocument();
    expect(screen.getByText("No chartable purchase or sale disclosures match this view.")).toBeInTheDocument();
  });

  it("shows a clear loading state while price and insider activity are assembled", async () => {
    let finishChart!: (value: Response) => void;
    const pendingChart = new Promise<Response>((resolve) => {
      finishChart = resolve;
    });
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/chart/AAPL?range=5y") return pendingChart;
      return response({ detail: "Not found" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    window.history.replaceState({}, "", "/?ticker=AAPL");
    render(<App />);
    const loading = await screen.findByRole("status");
    expect(loading).toHaveTextContent("AAPL");
    expect(loading).toHaveTextContent("Loading insider activity");
    expect(loading).toHaveTextContent("Matching price history with recent public Form 4 purchases and sales.");
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/api/discover"), expect.anything());

    finishChart(await response(chartPayload));
    expect(await screen.findByRole("heading", { name: "Apple Inc." })).toBeInTheDocument();
  });

  it("shows a directed recovery state when chart data fails", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/discover")) return response(discoverPayload);
      if (url.startsWith("/api/search")) return response(searchPayload);
      return response({ detail: "Price history provider timed out" }, 503);
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByRole("combobox", { name: "Search ticker or company" }), "AAPL");
    await user.click(screen.getByRole("button", { name: "Research" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This research desk could not be loaded.");
    expect(screen.getByText("Price history provider timed out")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("returns to Discover from the brand and clears the global search", async () => {
    installFetch();
    window.history.replaceState({}, "", "/?ticker=AAPL");
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("heading", { name: "Apple Inc." });

    await user.click(screen.getByRole("link", { name: "Disclosed — open Discover" }));

    expect(await screen.findByRole("heading", { name: "Insider activity, as it becomes public." })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Discover" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("combobox", { name: "Search ticker or company" })).toHaveValue("");
    expect(window.location.pathname + window.location.search).toBe("/");
  });

  it("syncs deep links when browser history changes", async () => {
    installFetch();
    render(<App />);
    await screen.findByRole("button", { name: /^Cluster purchase/i });

    window.history.pushState({}, "", "/?view=research");
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(await screen.findByRole("heading", { name: "See when insider trades became public." })).toBeInTheDocument();

    window.history.pushState({}, "", "/?ticker=AAPL");
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(await screen.findByRole("heading", { name: "Apple Inc." })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Search ticker or company" })).toHaveValue("AAPL");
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
