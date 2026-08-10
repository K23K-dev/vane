import { describe, expect, it } from "vitest";
import type { InsiderEvent } from "../lib/api";
import { anchorDate, buildDisclosureMarkers } from "./PriceChart";

function event(id: string, side: InsiderEvent["side"]): InsiderEvent {
  return {
    id,
    accessionNumber: id,
    filingUrl: "https://www.sec.gov/",
    form: "4",
    code: side === "purchase" ? "P" : "S",
    side,
    transactionDate: "2026-08-07",
    filingDate: "2026-08-08",
    markerDate: "2026-08-10",
    insiderName: "Test Insider",
    role: "Officer",
    securityTitle: "Common stock",
    derivative: false,
  };
}

describe("anchorDate", () => {
  const sessions = ["2026-08-07", "2026-08-10", "2026-08-11"];

  it("uses the first available market session on or after a public date", () => {
    expect(anchorDate("2026-08-08", sessions)).toBe("2026-08-10");
  });

  it("does not move an out-of-range disclosure backward or forward", () => {
    expect(anchorDate("2026-08-12", sessions)).toBeNull();
    expect(anchorDate("2026-08-06", sessions)).toBeNull();
  });
});

describe("buildDisclosureMarkers", () => {
  it("keeps purchase and sale directions distinct and emphasizes every disclosure uniformly", () => {
    const markers = buildDisclosureMarkers(new Map([
      ["2026-08-11", [event("sale", "sale")]],
      ["2026-08-10", [event("purchase-1", "purchase"), event("purchase-2", "purchase")]],
    ]));

    expect(markers).toHaveLength(2);
    expect(markers[0]).toMatchObject({
      time: "2026-08-10",
      position: "belowBar",
      shape: "arrowUp",
      text: "P ×2",
      size: 1.75,
    });
    expect(markers[1]).toMatchObject({
      time: "2026-08-11",
      position: "aboveBar",
      shape: "arrowDown",
      text: "S",
      size: 1.75,
    });
    expect(markers[0].color).not.toBe(markers[1].color);
  });

  it("keeps opposite sides on the same disclosure date separate", () => {
    const markers = buildDisclosureMarkers(new Map([
      ["2026-08-10", [event("purchase", "purchase"), event("sale", "sale")]],
    ]));

    expect(markers.map((marker) => marker.id)).toEqual([
      "2026-08-10:purchase",
      "2026-08-10:sale",
    ]);
  });
});
