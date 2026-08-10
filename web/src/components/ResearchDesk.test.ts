import { describe, expect, it } from "vitest";
import type { InsiderEvent } from "../lib/api";
import { buildDisclosureDensity } from "./ResearchDesk";

function event(id: string, markerDate: string, side: InsiderEvent["side"]): InsiderEvent {
  return {
    id,
    accessionNumber: id,
    filingUrl: "",
    form: "4",
    code: side === "purchase" ? "P" : "S",
    side,
    transactionDate: markerDate,
    filingDate: markerDate,
    markerDate,
    insiderName: "Test insider",
    role: "Officer",
    securityTitle: "Common stock",
    derivative: false,
  };
}

describe("buildDisclosureDensity", () => {
  it("uses equal chronological bins and keeps side composition truthful", () => {
    const density = buildDisclosureDensity([
      event("p-1", "2025-01-01", "purchase"),
      event("s-1", "2025-01-02", "sale"),
      event("p-2", "2025-01-04", "purchase"),
      event("s-2", "2025-01-08", "sale"),
      event("before", "2024-12-31", "purchase"),
      event("after", "2025-01-09", "sale"),
    ], ["2025-01-01", "2025-01-08"], 4);

    expect(density.bins).toHaveLength(4);
    expect(density.bins.map((bin) => [bin.startDate, bin.endDate])).toEqual([
      ["2025-01-01", "2025-01-02"],
      ["2025-01-03", "2025-01-04"],
      ["2025-01-05", "2025-01-06"],
      ["2025-01-07", "2025-01-08"],
    ]);
    expect(density.bins.map((bin) => [bin.purchaseCount, bin.saleCount])).toEqual([
      [1, 1],
      [1, 0],
      [0, 0],
      [0, 1],
    ]);
    expect(density.purchaseCount).toBe(2);
    expect(density.saleCount).toBe(2);
    expect(density.excludedCount).toBe(2);
    expect(density.maxCount).toBe(2);
  });

  it("counts every event instead of truncating dense histories", () => {
    const events = Array.from({ length: 130 }, (_, index) => (
      event(`event-${index}`, "2025-06-15", index % 2 === 0 ? "purchase" : "sale")
    ));

    const density = buildDisclosureDensity(events, ["2025-01-01", "2025-12-31"]);
    const countedEvents = density.bins.reduce((sum, bin) => sum + bin.total, 0);

    expect(countedEvents).toBe(130);
    expect(density.purchaseCount).toBe(65);
    expect(density.saleCount).toBe(65);
    expect(density.bins.flatMap((bin) => bin.eventIds)).toHaveLength(130);
  });

  it("falls back to the event extent when price dates are unavailable", () => {
    const density = buildDisclosureDensity([
      event("first", "2025-01-10", "purchase"),
      event("last", "2025-02-10", "sale"),
    ], [], 2);

    expect(density.startDate).toBe("2025-01-10");
    expect(density.endDate).toBe("2025-02-10");
    expect(density.bins).toHaveLength(2);
    expect(density.bins.reduce((sum, bin) => sum + bin.total, 0)).toBe(2);
    expect(density.excludedCount).toBe(0);
  });
});
