import { describe, expect, it } from "vitest";
import type { InsiderEvent } from "./api";
import { groupDisclosureEvents } from "./disclosures";

function event(
  id: string,
  insiderName: string,
  overrides: Partial<InsiderEvent> = {},
): InsiderEvent {
  return {
    id,
    accessionNumber: "0000000000-26-000001",
    filingUrl: "https://www.sec.gov/example",
    form: "4",
    code: "S",
    side: "sale",
    transactionDate: "2026-05-01",
    filingDate: "2026-05-05",
    markerDate: "2026-05-06",
    insiderName,
    role: "Officer",
    securityTitle: "Common Stock",
    shares: 1,
    price: 100,
    value: 100,
    ownership: "Direct",
    derivative: false,
    ...overrides,
  };
}

describe("groupDisclosureEvents", () => {
  it("pages unique SEC owners while preserving and summarizing every shown row", () => {
    const groups = groupDisclosureEvents([
      event("a-1", "Jane Smith", { ownerKeys: ["0001"], shares: 2, price: 100, value: 200 }),
      event("a-2", "JANE SMITH", { ownerKeys: ["0001"], shares: 3, price: 200, value: 600 }),
      event("b-1", "Jordan Lee", { ownerKeys: ["0002"] }),
    ]);

    expect(groups).toHaveLength(2);
    expect(groups[0]).toMatchObject({
      insiderName: "Jane Smith",
      transactionCount: 2,
      eventIds: ["a-1", "a-2"],
      combinedValue: 800,
      combinedShares: 5,
      averagePrice: 160,
    });
  });

  it("normalizes fallback names but never collapses unknown owners", () => {
    const groups = groupDisclosureEvents([
      event("known-1", "  Jane   Smith "),
      event("known-2", "jane smith"),
      event("unknown-1", "Unknown insider"),
      event("unknown-2", "Unknown insider"),
    ]);

    expect(groups.map((group) => group.eventIds)).toEqual([
      ["known-1", "known-2"],
      ["unknown-1"],
      ["unknown-2"],
    ]);
  });

  it("keeps opposite sides separate and avoids combining unlike securities", () => {
    const groups = groupDisclosureEvents([
      event("sale-stock", "Jane Smith", { ownerKeys: ["0001"] }),
      event("sale-option", "Jane Smith", {
        ownerKeys: ["0001"],
        derivative: true,
        securityTitle: "Stock option",
      }),
      event("purchase", "Jane Smith", {
        ownerKeys: ["0001"],
        code: "P",
        side: "purchase",
      }),
    ]);

    expect(groups).toHaveLength(2);
    expect(groups[0]).toMatchObject({ transactionCount: 2, combinedValue: 200 });
    expect(groups[0].combinedShares).toBeUndefined();
    expect(groups[0].averagePrice).toBeUndefined();
    expect(groups[1].side).toBe("purchase");
  });

});
