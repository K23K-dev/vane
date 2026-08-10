import { afterEach, describe, expect, it, vi } from "vitest";
import { CHART_EVENT_LIMIT, getChartData, getDiscoverData, searchTickers } from "./api";

function response(payload: unknown) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(payload) } as Response);
}

describe("API normalization", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("normalizes search aliases", async () => {
    vi.stubGlobal("fetch", vi.fn(() => response({ items: [{ symbol: "msft", name: "Microsoft", issuer_cik: 789019 }] })));
    await expect(searchTickers("msf")).resolves.toEqual([
      { ticker: "MSFT", companyName: "Microsoft", cik: "789019", exchange: undefined },
    ]);
  });

  it("normalizes grouped market disclosures and requests the latest side view", async () => {
    const fetchMock = vi.fn(() => response({
      fetched_at: "2026-08-10T08:30:00Z",
      as_of: "2026-08-10",
      warnings: ["A source was delayed"],
      items: [
        {
          id: "lite-casey-p",
          ticker: "lite",
          company_name: "Lumentum Holdings Inc.",
          exchange: "NASDAQ",
          cik: 1633978,
          side: "P",
          insider_name: "Casey Taylor",
          role: "Director",
          transaction_date_start: "2026-08-05T00:00:00Z",
          transaction_date_end: "2026-08-07",
          filing_date: "2026-08-09",
          accepted_at: "2026-08-09T17:12:00-04:00",
          combined_value: "$1,250,000",
          combined_shares: "25,000",
          weighted_price: "50",
          ownership: "D",
          form: "4",
          transaction_count: "3",
          cluster_size: 2,
        },
        { id: "invalid-side", ticker: "BAD", company_name: "Bad", insider_name: "Nobody", side: "A" },
      ],
    }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await getDiscoverData("purchase");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/discover?side=purchase&sort=latest",
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
    expect(result).toEqual({
      fetchedAt: "2026-08-10T08:30:00Z",
      asOf: "2026-08-10",
      warnings: ["A source was delayed"],
      items: [{
        id: "lite-casey-p",
        ticker: "LITE",
        companyName: "Lumentum Holdings Inc.",
        exchange: "NASDAQ",
        cik: "1633978",
        side: "purchase",
        insiderName: "Casey Taylor",
        role: "Director",
        transactionDateStart: "2026-08-05",
        transactionDateEnd: "2026-08-07",
        filingDate: "2026-08-09",
        acceptedAt: "2026-08-09T17:12:00-04:00",
        value: 1_250_000,
        shares: 25_000,
        price: 50,
        ownership: "Direct",
        form: "4",
        transactionCount: 3,
        clusterSize: 2,
      }],
    });
  });

  it("keeps only P and S events and computes missing transaction value", async () => {
    vi.stubGlobal("fetch", vi.fn(() => response({
      symbol: "TEST",
      name: "Test Company",
      bars: [{ time: "2026-01-02", open: 10, high: 12, low: 9, adjustedClose: 11, volume: "1000" }],
      transactions: [
        {
          event_id: "p-1",
          transaction_code: "P",
          trade_date: "2026-01-01",
          filingDate: "2026-01-02",
          reporting_owner: "Casey Doe",
          owner_keys: ["0000000001"],
          transactionShares: "100",
          transactionPrice: "10.50",
          ownership_type: "D",
        },
        { event_id: "grant", transaction_code: "A", marker_date: "2026-01-02" },
      ],
    })));

    const result = await getChartData("test", "5y");
    expect(result.prices).toHaveLength(1);
    expect(result.events).toHaveLength(1);
    expect(result.events[0]).toMatchObject({
      code: "P",
      side: "purchase",
      value: 1050,
      ownership: "Direct",
      ownerKeys: ["0000000001"],
    });
  });

  it("does not promote another Form 4 code from its side label", async () => {
    vi.stubGlobal("fetch", vi.fn(() => response({
      ticker: "AAPL",
      prices: [],
      events: [{
        code: "G",
        side: "purchase",
        marker_date: "2026-08-08",
        transaction_date: "2026-08-07",
      }],
    })));

    const result = await getChartData("AAPL", "1y");
    expect(result.events).toEqual([]);
  });

  it("drops events that have no public filing or marker date", async () => {
    vi.stubGlobal("fetch", vi.fn(() => response({
      ticker: "AAPL",
      prices: [],
      events: [{
        code: "P",
        transaction_date: "2026-08-07",
      }],
    })));

    const result = await getChartData("AAPL", "1y");
    expect(result.events).toEqual([]);
  });

  it("keeps only the 250 most recent transactions and preserves the reported total", async () => {
    const start = Date.parse("2026-08-07T12:00:00Z");
    const transactions = Array.from({ length: CHART_EVENT_LIMIT + 2 }, (_, index) => ({
      id: `event-${String(index).padStart(4, "0")}`,
      code: "S",
      transaction_date: "2026-08-04",
      filing_date: "2026-08-07",
      accepted_at: new Date(start + index * 1_000).toISOString(),
      marker_date: "2026-08-07",
    }));
    vi.stubGlobal("fetch", vi.fn(() => response({
      ticker: "RDDT",
      prices: [],
      transactions,
      total_event_count: 1_234,
      events_truncated: true,
    })));

    const result = await getChartData("RDDT", "5y");

    expect(result.events).toHaveLength(CHART_EVENT_LIMIT);
    expect(result.events[0].id).toBe(`event-${String(CHART_EVENT_LIMIT + 1).padStart(4, "0")}`);
    expect(result.events.at(-1)?.id).toBe("event-0002");
    expect(result.totalEventCount).toBe(1_234);
    expect(result.eventsTruncated).toBe(true);
  });
});
