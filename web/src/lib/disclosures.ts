import type { EventSide, InsiderEvent } from "./api";

export interface FilingSource {
  accessionNumber: string;
  url: string;
}

export interface InsiderDisclosureGroup {
  key: string;
  side: EventSide;
  insiderName: string;
  representative: InsiderEvent;
  events: InsiderEvent[];
  eventIds: string[];
  transactionCount: number;
  combinedValue?: number;
  combinedShares?: number;
  averagePrice?: number;
  ownership?: string;
  natureOfOwnership?: string;
  filingSources: FilingSource[];
}

function normalizedIdentityPart(value: string): string {
  return value.normalize("NFKC").trim().replace(/\s+/g, " ").toLocaleUpperCase("en-US");
}

/**
 * SEC reporting-owner keys are authoritative when available. Older cached API
 * responses fall back to a conservatively normalized display name.
 */
export function disclosureInsiderKey(event: InsiderEvent): string {
  const ownerKeys = [...new Set(
    (event.ownerKeys ?? []).map(normalizedIdentityPart).filter(Boolean),
  )].sort();
  if (ownerKeys.length) return `owner:${ownerKeys.join("|")}`;

  const name = normalizedIdentityPart(event.insiderName);
  if (name && name !== "UNKNOWN INSIDER") return `name:${name}`;

  // Never collapse unrelated records whose owner identity is unavailable.
  return `event:${event.id}`;
}

function completeSum(
  events: InsiderEvent[],
  select: (event: InsiderEvent) => number | undefined,
): number | undefined {
  const values = events.map(select);
  if (values.some((value) => value === undefined || !Number.isFinite(value))) return undefined;
  return (values as number[]).reduce((total, value) => total + value, 0);
}

function summarizeGroup(key: string, events: InsiderEvent[]): InsiderDisclosureGroup {
  const representative = events[0];
  const securityKinds = new Set(events.map((event) => (
    `${event.derivative ? "derivative" : "stock"}:${normalizedIdentityPart(event.securityTitle)}`
  )));
  const canCombineShares = securityKinds.size === 1;
  const combinedShares = canCombineShares
    ? completeSum(events, (event) => event.shares)
    : undefined;
  const weightedNotional = canCombineShares
    ? completeSum(events, (event) => (
      event.shares !== undefined && event.price !== undefined
        ? event.shares * event.price
        : undefined
    ))
    : undefined;
  const averagePrice = events.length === 1
    ? representative.price
    : combinedShares && weightedNotional !== undefined
      ? weightedNotional / combinedShares
      : undefined;
  const ownerships = [...new Set(events.map((event) => event.ownership).filter(Boolean))] as string[];
  const ownership = ownerships.length === 1
    ? ownerships[0]
    : ownerships.length > 1 ? "Mixed" : undefined;
  const ownershipNotes = [...new Set(
    events.map((event) => event.natureOfOwnership?.trim()).filter(Boolean),
  )] as string[];
  const filingSources = [...new Map(
    events
      .filter((event) => event.filingUrl)
      .map((event) => [event.filingUrl, {
        accessionNumber: event.accessionNumber,
        url: event.filingUrl,
      }]),
  ).values()];

  return {
    key,
    side: representative.side,
    insiderName: representative.insiderName,
    representative,
    events,
    eventIds: events.map((event) => event.id),
    transactionCount: events.length,
    combinedValue: completeSum(events, (event) => event.value),
    combinedShares,
    averagePrice,
    ownership,
    natureOfOwnership: ownershipNotes.length === 1 ? ownershipNotes[0] : undefined,
    filingSources,
  };
}

/** Groups one inspected chart cluster into one pager item per insider and side. */
export function groupDisclosureEvents(events: InsiderEvent[]): InsiderDisclosureGroup[] {
  const grouped = new Map<string, InsiderEvent[]>();
  for (const event of events) {
    const key = `${event.side}:${disclosureInsiderKey(event)}`;
    const group = grouped.get(key) ?? [];
    group.push(event);
    grouped.set(key, group);
  }
  return [...grouped.entries()].map(([key, group]) => summarizeGroup(key, group));
}
