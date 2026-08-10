import { describe, expect, it } from "vitest";
import type { InsiderEvent } from "../lib/api";
import {
  anchorDate,
  buildChartA11ySummary,
  buildDisclosureOverlayMarkers,
  focusLogicalRange,
} from "./PriceChart";

function event(id: string, side: InsiderEvent["side"], insiderName = "Test Insider"): InsiderEvent {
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
    insiderName,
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

describe("buildDisclosureOverlayMarkers", () => {
  it("keeps the side letter centered in its circle and moves group counts to a separate badge", () => {
    const markers = buildDisclosureOverlayMarkers(new Map([
      ["2026-08-11", [event("sale", "sale")]],
      ["2026-08-10", [
        event("purchase-1", "purchase"),
        event("purchase-2", "purchase"),
        event("purchase-3", "purchase", "Other Insider"),
      ]],
    ]));

    expect(markers).toHaveLength(2);
    expect(markers[0]).toMatchObject({
      time: "2026-08-10",
      side: "purchase",
      label: "P",
      count: 2,
      countLabel: "\u00d72",
      eventIds: ["purchase-1", "purchase-2", "purchase-3"],
      fillColor: "#007A52",
      selected: false,
    });
    expect(markers[1]).toMatchObject({
      time: "2026-08-11",
      side: "sale",
      label: "S",
      count: 1,
      countLabel: null,
      fillColor: "#C52233",
      selected: false,
    });
  });

  it("keeps opposite sides on the same disclosure date separate", () => {
    const markers = buildDisclosureOverlayMarkers(new Map([
      ["2026-08-10", [event("purchase", "purchase"), event("sale", "sale")]],
    ]));

    expect(markers.map((marker) => marker.id)).toEqual([
      "2026-08-10:purchase",
      "2026-08-10:sale",
    ]);
  });

  it("flags the selected group for an outer ring without replacing its side fill", () => {
    const selected = event("selected", "sale");
    const markers = buildDisclosureOverlayMarkers(
      new Map([["2026-08-10", [selected, event("other", "purchase")]]]),
      new Set([selected.id]),
    );

    expect(markers.find((marker) => marker.id === "2026-08-10:sale")).toMatchObject({
      fillColor: "#C52233",
      selected: true,
      eventIds: ["selected"],
    });
  });
});

describe("buildChartA11ySummary", () => {
  it("names the date span, adjusted close endpoints, and chartable event count", () => {
    const summary = buildChartA11ySummary([
      { date: "2026-08-07", open: 10, high: 12, low: 9, close: 11, volume: 100 },
      { date: "2026-08-10", open: 11, high: 13, low: 10, close: 12.5, volume: 120 },
    ], [event("inside", "purchase"), { ...event("outside", "sale"), markerDate: "2026-08-11" }], "USD");

    expect(summary).toBe(
      "Adjusted daily price from 2026-08-07 to 2026-08-10, from $11.00 to $12.50. 1 chartable insider transaction.",
    );
  });
});

describe("focusLogicalRange", () => {
  const sessions = Array.from({ length: 240 }, (_, index) => (
    `2026-${String(Math.floor(index / 28) + 1).padStart(2, "0")}-${String((index % 28) + 1).padStart(2, "0")}`
  ));

  it("centers a filing in a 120-session window", () => {
    expect(focusLogicalRange(sessions[120], sessions)).toEqual({ from: 60, to: 179 });
  });

  it("keeps the full window inside the available history near either edge", () => {
    expect(focusLogicalRange(sessions[5], sessions)).toEqual({ from: 0, to: 119 });
    expect(focusLogicalRange(sessions[235], sessions)).toEqual({ from: 120, to: 239 });
  });

  it("uses the next market session without moving an out-of-range filing", () => {
    const sparseSessions = ["2026-08-07", "2026-08-10", "2026-08-11"];
    expect(focusLogicalRange("2026-08-08", sparseSessions)).toEqual({ from: 0, to: 2 });
    expect(focusLogicalRange("2026-08-12", sparseSessions)).toBeNull();
  });

  it("clamps a custom window to at least one session", () => {
    expect(focusLogicalRange(sessions[25], sessions, 0)).toEqual({ from: 25, to: 25 });
  });
});
