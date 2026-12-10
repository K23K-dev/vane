import { afterEach, describe, expect, it, vi } from "vitest";
import { getDiscoverData } from "./api";

function response(payload: unknown) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(payload) } as Response);
}

describe("API normalization", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("normalizes grouped market disclosures and requests the latest side view", async () => {
    const fetchMock = vi.fn(() => response({
      fetched_at: "2026-08-10T08:30:00Z",
      as_of: "2026-08-10",
      warnings: ["A source was delayed"],
      items: [
        {
          id: "lite-casey-p",
          filing_url: "https://www.sec.gov/Archives/edgar/data/1633978/example-index.htm",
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
        filingUrl: "https://www.sec.gov/Archives/edgar/data/1633978/example-index.htm",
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
});
