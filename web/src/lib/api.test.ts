import { afterEach, describe, expect, it, vi } from "vitest";
import { getChartData, searchTickers } from "./api";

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
    expect(result.events[0]).toMatchObject({ code: "P", side: "purchase", value: 1050, ownership: "Direct" });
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
});
