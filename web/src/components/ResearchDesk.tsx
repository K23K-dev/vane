import { Fragment, useEffect, useMemo, useState } from "react";
import PriceChart from "./PriceChart";
import type { ChartData, InsiderEvent, SideFilter } from "../lib/api";
import {
  groupDisclosureEvents,
  type InsiderDisclosureGroup,
} from "../lib/disclosures";
import {
  disclosureLag,
  formatDate,
  formatDateTime,
  formatMoney,
  formatNumber,
  formatPrice,
} from "../lib/format";

const FILTERS: { label: string; value: SideFilter }[] = [
  { label: "Both", value: "both" },
  { label: "Purchases", value: "purchase" },
  { label: "Sales", value: "sale" },
];

const DAY_IN_MS = 24 * 60 * 60 * 1000;
export const DISCLOSURE_DENSITY_BIN_COUNT = 30;

export interface DisclosureDensityBin {
  startDate: string;
  endDate: string;
  purchaseCount: number;
  saleCount: number;
  total: number;
  eventIds: string[];
}

export interface DisclosureDensity {
  bins: DisclosureDensityBin[];
  startDate?: string;
  endDate?: string;
  purchaseCount: number;
  saleCount: number;
  excludedCount: number;
  maxCount: number;
}

function dateTimestamp(value: string) {
  const match = value.match(/^\d{4}-\d{2}-\d{2}/);
  if (!match) return undefined;
  const timestamp = Date.parse(`${match[0]}T00:00:00Z`);
  return Number.isFinite(timestamp) ? timestamp : undefined;
}

function dateFromTimestamp(timestamp: number) {
  return new Date(timestamp).toISOString().slice(0, 10);
}

/**
 * Builds equal-duration chronological bins over the displayed price domain.
 * Events outside that domain are reported, never clamped into an edge bin.
 */
export function buildDisclosureDensity(
  events: InsiderEvent[],
  priceDates: string[],
  requestedBinCount = DISCLOSURE_DENSITY_BIN_COUNT,
): DisclosureDensity {
  const eventTimes = events.map((event) => ({ event, timestamp: dateTimestamp(event.markerDate) }));
  const priceTimes = priceDates
    .map(dateTimestamp)
    .filter((timestamp): timestamp is number => timestamp !== undefined);
  const fallbackTimes = eventTimes
    .map(({ timestamp }) => timestamp)
    .filter((timestamp): timestamp is number => timestamp !== undefined);
  const domainTimes = priceTimes.length ? priceTimes : fallbackTimes;

  if (!domainTimes.length) {
    return {
      bins: [],
      purchaseCount: 0,
      saleCount: 0,
      excludedCount: events.length,
      maxCount: 0,
    };
  }

  const start = Math.min(...domainTimes);
  const end = Math.max(...domainTimes);
  const endExclusive = end + DAY_IN_MS;
  const duration = endExclusive - start;
  const availableDays = Math.max(1, Math.ceil(duration / DAY_IN_MS));
  const binCount = Math.min(
    availableDays,
    Math.max(1, Math.floor(Number.isFinite(requestedBinCount) ? requestedBinCount : DISCLOSURE_DENSITY_BIN_COUNT)),
  );
  const bins: DisclosureDensityBin[] = Array.from({ length: binCount }, (_, index) => {
    const binStart = start + Math.floor((duration * index) / binCount);
    const nextBinStart = start + Math.floor((duration * (index + 1)) / binCount);
    return {
      startDate: dateFromTimestamp(binStart),
      endDate: dateFromTimestamp(Math.max(binStart, nextBinStart - 1)),
      purchaseCount: 0,
      saleCount: 0,
      total: 0,
      eventIds: [],
    };
  });

  let purchaseCount = 0;
  let saleCount = 0;
  let excludedCount = 0;

  eventTimes.forEach(({ event, timestamp }) => {
    if (timestamp === undefined || timestamp < start || timestamp > end) {
      excludedCount += 1;
      return;
    }

    const index = Math.min(binCount - 1, Math.floor(((timestamp - start) / duration) * binCount));
    const bin = bins[index];
    bin.total += 1;
    bin.eventIds.push(event.id);
    if (event.side === "purchase") {
      bin.purchaseCount += 1;
      purchaseCount += 1;
    } else {
      bin.saleCount += 1;
      saleCount += 1;
    }
  });

  return {
    bins,
    startDate: dateFromTimestamp(start),
    endDate: dateFromTimestamp(end),
    purchaseCount,
    saleCount,
    excludedCount,
    maxCount: Math.max(0, ...bins.map((bin) => bin.total)),
  };
}

function SideMark({ side }: { side: InsiderEvent["side"] }) {
  return (
    <span className={`side-mark side-mark--${side}`} aria-hidden="true">
      {side === "purchase" ? "P" : "S"}
    </span>
  );
}

function ChevronIcon({ direction }: { direction: "left" | "right" }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20">
      <path d={direction === "left" ? "m12.5 4.5-5 5.5 5 5.5" : "m7.5 4.5 5 5.5-5 5.5"} />
    </svg>
  );
}

function ExternalLinkIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20">
      <path d="M8 4H4.75A1.75 1.75 0 0 0 3 5.75v9.5C3 16.22 3.78 17 4.75 17h9.5A1.75 1.75 0 0 0 16 15.25V12M11 3h6v6M17 3l-8 8" />
    </svg>
  );
}

function compactDate(value: string) {
  const date = new Date(`${value.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(date.valueOf())) return value;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function formatDateSpan(values: string[]): string {
  const dates = [...new Set(values.map((value) => value.slice(0, 10)).filter(Boolean))].sort();
  if (!dates.length) return "—";
  if (dates.length === 1) return formatDate(dates[0]);
  return `${formatDate(dates[0])} – ${formatDate(dates.at(-1))}`;
}

function formatFiledSpan(events: InsiderEvent[]): string {
  const filedMoments = [...new Set(
    events.map((event) => event.acceptedAt ?? event.filingDate).filter(Boolean),
  )].sort();
  if (!filedMoments.length) return "—";
  if (filedMoments.length === 1) return formatDateTime(filedMoments[0]);

  const filedDates = [...new Set(filedMoments.map((value) => value.slice(0, 10)))];
  if (filedDates.length === 1) {
    return `${formatDate(filedDates[0])} · ${filedMoments.length} filings`;
  }
  return `${formatDate(filedDates[0])} – ${formatDate(filedDates.at(-1))}`;
}

function DisclosureIndex({
  events,
  priceDates,
  filter,
  loadedEventCount,
  eventsTruncated,
  selectedEventId,
  currency,
  onFilterChange,
  onInspect,
}: {
  events: InsiderEvent[];
  priceDates: string[];
  filter: SideFilter;
  loadedEventCount: number;
  eventsTruncated: boolean;
  selectedEventId?: string;
  currency: string;
  onFilterChange: (filter: SideFilter) => void;
  onInspect: (event: InsiderEvent) => void;
}) {
  const density = useMemo(() => buildDisclosureDensity(events, priceDates), [events, priceDates]);

  return (
    <section className="disclosure-index" aria-label="Insider disclosures">
      <div className="side-filter" role="group" aria-label="Transaction type">
        {FILTERS.map((item) => (
          <button
            type="button"
            key={item.value}
            aria-pressed={filter === item.value}
            onClick={() => onFilterChange(item.value)}
          >
            {item.value !== "both" && <span className={`filter-dot filter-dot--${item.value}`} />}
            {item.label}
          </button>
        ))}
      </div>

      <div className="disclosure-density">
        <div className="disclosure-density__label">
          <span>{eventsTruncated ? `Recent ${loadedEventCount} event density` : "Five-year event density"}</span>
          <span>Oldest to newest</span>
        </div>
        <p className="disclosure-density__summary">
          <span className="is-purchase">{density.purchaseCount} purchase{density.purchaseCount === 1 ? "" : "s"}</span>
          <span className="is-sale">{density.saleCount} sale{density.saleCount === 1 ? "" : "s"}</span>
          {density.excludedCount > 0 && <span>{density.excludedCount} outside price range</span>}
        </p>
        <div className="disclosure-density__bars" aria-hidden="true">
          {density.bins.map((bin, index) => {
            const selected = selectedEventId ? bin.eventIds.includes(selectedEventId) : false;
            const height = density.maxCount ? (bin.total / density.maxCount) * 100 : 0;
            const title = `${bin.startDate} to ${bin.endDate}: ${bin.purchaseCount} purchases, ${bin.saleCount} sales`;
            return (
              <i className="disclosure-density__bin" key={`${bin.startDate}-${index}`} title={title}>
                {bin.total > 0 && (
                  <span
                    className={`disclosure-density__bar${selected ? " is-selected" : ""}`}
                    style={{ height: `${height}%` }}
                  >
                    {bin.purchaseCount > 0 && (
                      <span
                        className="disclosure-density__segment disclosure-density__segment--purchase"
                        style={{ flexGrow: bin.purchaseCount }}
                      />
                    )}
                    {bin.saleCount > 0 && (
                      <span
                        className="disclosure-density__segment disclosure-density__segment--sale"
                        style={{ flexGrow: bin.saleCount }}
                      />
                    )}
                  </span>
                )}
              </i>
            );
          })}
        </div>
        {density.bins.some((bin) => bin.total > 0) && (
          <ol className="sr-only" aria-label="Event density by date range">
            {density.bins.filter((bin) => bin.total > 0).map((bin) => (
              <li key={`${bin.startDate}-${bin.endDate}`}>
                {formatDate(bin.startDate)} to {formatDate(bin.endDate)}: {bin.purchaseCount} purchase{bin.purchaseCount === 1 ? "" : "s"} and {bin.saleCount} sale{bin.saleCount === 1 ? "" : "s"}.
              </li>
            ))}
          </ol>
        )}
      </div>

      {events.length ? (
        <ol className="disclosure-list">
          {events.map((event, index) => {
            const year = event.markerDate.slice(0, 4);
            const previousYear = events[index - 1]?.markerDate.slice(0, 4);
            const selected = event.id === selectedEventId;
            return (
              <Fragment key={event.id}>
                {year !== previousYear && <li className="disclosure-list__year" aria-hidden="true">{year}</li>}
                <li>
                  <button
                    type="button"
                    className={selected ? "is-selected" : undefined}
                    aria-current={selected ? "true" : undefined}
                    aria-label={`${event.side === "purchase" ? "Purchase" : "Sale"} by ${event.insiderName}, public ${formatDate(event.markerDate)}, ${formatMoney(event.value, currency)}`}
                    onClick={() => onInspect(event)}
                  >
                    <SideMark side={event.side} />
                    <span className="disclosure-list__date">{compactDate(event.markerDate)}</span>
                    <span className="disclosure-list__person">
                      <strong>{event.insiderName}</strong>
                      <small>{event.role}</small>
                    </span>
                    <span className="disclosure-list__value">{formatMoney(event.value, currency)}</span>
                  </button>
                </li>
              </Fragment>
            );
          })}
        </ol>
      ) : (
        <div className="disclosure-index__empty">
          <strong>No matching disclosures</strong>
          <p>No chartable {filter === "both" ? "purchase or sale" : filter} disclosures match this view.</p>
        </div>
      )}
    </section>
  );
}

function EventDossier({
  groups,
  index,
  currency,
  onIndexChange,
}: {
  groups: InsiderDisclosureGroup[];
  index: number;
  currency: string;
  onIndexChange: (index: number) => void;
}) {
  const group = groups[index];
  if (!group) {
    return (
      <aside className="event-dossier event-dossier--empty" aria-labelledby="dossier-title">
        <div className="pane-heading">
          <h2 id="dossier-title">Selected disclosure</h2>
        </div>
        <div className="event-dossier__empty-body">
          <svg aria-hidden="true" viewBox="0 0 56 56">
            <path d="M10 45V11h36v34H10Z" />
            <path d="M17 20h22M17 28h22M17 36h14" />
          </svg>
          <h3>Choose a disclosure</h3>
          <p>Select a marker or disclosure row to inspect the transaction and its public filing trail.</p>
        </div>
      </aside>
    );
  }

  const event = group.representative;
  const grouped = group.transactionCount > 1;
  const isSingleSideCluster = groups.length > 1 && groups.every((item) => item.side === event.side);
  const sideLabel = event.side === "purchase" ? "Purchase" : "Sale";
  const dossierLabel = isSingleSideCluster
    ? `Cluster ${sideLabel.toLowerCase()} \u00b7 ${groups.length} insiders`
    : sideLabel;
  const disclosureLags = [...new Set(
    group.events.map((item) => disclosureLag(item.transactionDate, item.filingDate)),
  )];
  const disclosureLagLabel = disclosureLags.length === 1 ? disclosureLags[0] : "Varies";
  return (
    <aside className="event-dossier" aria-labelledby="dossier-title">
      <div className="pane-heading event-dossier__heading">
        <div>
          <h2 id="dossier-title">Selected disclosure</h2>
          <p>Market marker uses the first available session after public filing.</p>
        </div>
        {groups.length > 1 && (
          <div className="event-dossier__pager" aria-label="Insiders in this chart marker">
            <button type="button" onClick={() => onIndexChange((index - 1 + groups.length) % groups.length)} aria-label="Previous insider">
              <ChevronIcon direction="left" />
            </button>
            <span>{index + 1} of {groups.length}</span>
            <button type="button" onClick={() => onIndexChange((index + 1) % groups.length)} aria-label="Next insider">
              <ChevronIcon direction="right" />
            </button>
          </div>
        )}
      </div>

      <div className="event-dossier__body">
        <div className="event-dossier__identity">
          <span className={`event-dossier__side event-dossier__side--${event.side}`}>
            <SideMark side={event.side} />
            <span>{dossierLabel}</span>
          </span>
          <h3>{group.insiderName}</h3>
          <p>{event.role}</p>
        </div>

        <dl className="event-dossier__facts">
          <div><dt>{grouped ? "Combined value shown" : "Transaction value"}</dt><dd>{formatMoney(group.combinedValue, currency)}</dd></div>
          <div><dt>{grouped ? "Shares shown" : "Shares"}</dt><dd>{formatNumber(group.combinedShares, 3)}</dd></div>
          <div><dt>{grouped ? "Weighted avg. price" : "Price"}</dt><dd>{formatPrice(group.averagePrice, currency)}</dd></div>
          <div><dt>{grouped ? "Transactions shown" : "Owned after"}</dt><dd>{grouped ? formatNumber(group.transactionCount) : formatNumber(event.postTransactionShares, 3)}</dd></div>
          <div><dt>Ownership</dt><dd>{group.ownership ?? "Not reported"}</dd></div>
          <div><dt>Disclosure lag</dt><dd>{disclosureLagLabel}</dd></div>
        </dl>

        <ol className="filing-timeline" aria-label="Disclosure timing">
          <li>
            <span className="filing-timeline__node" />
            <div><strong>{grouped ? "Trades" : "Trade"}</strong><time>{formatDateSpan(group.events.map((item) => item.transactionDate))}</time></div>
          </li>
          <li>
            <span className="filing-timeline__node" />
            <div><strong>Filed</strong><time>{formatFiledSpan(group.events)}</time></div>
          </li>
          <li className="is-public">
            <span className="filing-timeline__node" />
            <div><strong>Public on chart</strong><time>{formatDateSpan(group.events.map((item) => item.markerDate))}</time></div>
          </li>
        </ol>

        {group.natureOfOwnership && <p className="event-dossier__note">{group.natureOfOwnership}</p>}
      </div>
      <div className="event-dossier__action">
        {group.filingSources.length ? (
          group.filingSources.map((source, sourceIndex) => (
            <a
              className="filing-link"
              href={source.url}
              key={source.url}
              target="_blank"
              rel="noreferrer"
              aria-label={`Open SEC filing${group.filingSources.length === 1 ? "" : ` ${sourceIndex + 1}`} for ${group.insiderName} in a new tab`}
            >
              {group.filingSources.length === 1 ? "Open SEC filing" : `Open SEC filing ${sourceIndex + 1}`}
              <ExternalLinkIcon />
            </a>
          ))
        ) : (
          <span className="filing-link filing-link--disabled">Source link unavailable</span>
        )}
      </div>
    </aside>
  );
}

export default function ResearchDesk({
  data,
  filter,
  onFilterChange,
}: {
  data: ChartData;
  filter: SideFilter;
  onFilterChange: (filter: SideFilter) => void;
}) {
  const [inspectedEvents, setInspectedEvents] = useState<InsiderEvent[]>([]);
  const [inspectedIndex, setInspectedIndex] = useState(0);
  const [chartFocus, setChartFocus] = useState<{ date?: string; requestId: number }>({ requestId: 0 });

  const filteredEvents = useMemo(() => (
    filter === "both" ? data.events : data.events.filter((event) => event.side === filter)
  ), [data.events, filter]);
  const priceDates = useMemo(() => data.prices.map((price) => price.date), [data.prices]);
  const visibleInspectedEvents = useMemo(() => {
    const filteredIds = new Set(filteredEvents.map((event) => event.id));
    const retained = inspectedEvents.filter((event) => filteredIds.has(event.id));
    return retained.length ? retained : filteredEvents.slice(0, 1);
  }, [filteredEvents, inspectedEvents]);
  const visibleInspectedGroups = useMemo(
    () => groupDisclosureEvents(visibleInspectedEvents),
    [visibleInspectedEvents],
  );
  const visibleInspectedIndex = Math.min(
    inspectedIndex,
    Math.max(0, visibleInspectedGroups.length - 1),
  );

  useEffect(() => {
    setInspectedEvents(filteredEvents.slice(0, 1));
    setInspectedIndex(0);
  }, [filteredEvents]);

  function inspect(events: InsiderEvent[]) {
    setInspectedEvents(events);
    setInspectedIndex(0);
  }

  function inspectAndFocus(event: InsiderEvent) {
    inspect([event]);
    setChartFocus((current) => ({ date: event.markerDate, requestId: current.requestId + 1 }));
  }

  const latestPrice = data.prices.at(-1);
  const selectedGroup = visibleInspectedGroups[visibleInspectedIndex];
  const selectedEvent = selectedGroup?.representative;
  const purchaseCount = data.events.filter((event) => event.side === "purchase").length;
  const saleCount = data.events.length - purchaseCount;

  return (
    <main className="workspace">
      <section className="instrument-bar" aria-labelledby="instrument-name">
        <div className="instrument-bar__identity">
          <span className="instrument-bar__ticker">{data.ticker}</span>
          <div>
            <h1 id="instrument-name">{data.companyName}</h1>
            {data.exchange && <p>{data.exchange}</p>}
          </div>
        </div>
        <dl className="instrument-bar__summary">
          <div className="instrument-bar__quote" title={`Adjusted close${data.asOf ? ` as of ${formatDate(data.asOf)}` : ""}`}>
            <dt>Adjusted close</dt>
            <dd>{formatPrice(latestPrice?.close, data.currency)}</dd>
          </div>
          <div><dt>{data.eventsTruncated ? "Purchases shown" : "Purchases"}</dt><dd className="is-purchase">{purchaseCount}</dd></div>
          <div><dt>{data.eventsTruncated ? "Sales shown" : "Sales"}</dt><dd className="is-sale">{saleCount}</dd></div>
          <div><dt>Price through</dt><dd>{formatDate(data.asOf ?? latestPrice?.date)}</dd></div>
        </dl>
      </section>

      <section className="research-desk" aria-label={`${data.ticker} five-year insider research desk`}>
        <DisclosureIndex
          events={filteredEvents}
          priceDates={priceDates}
          filter={filter}
          loadedEventCount={data.events.length}
          eventsTruncated={data.eventsTruncated}
          selectedEventId={selectedEvent?.id}
          currency={data.currency}
          onFilterChange={onFilterChange}
          onInspect={inspectAndFocus}
        />

        <section className="research-chart" aria-label="Price and insider disclosures">
          <div className="research-chart__canvas">
            {data.prices.length ? (
              <PriceChart
                prices={data.prices}
                events={filteredEvents}
                currency={data.currency}
                focusDate={chartFocus.date}
                focusRequestId={chartFocus.requestId}
                selectedEventIds={selectedGroup?.eventIds ?? []}
                onInspect={inspect}
              />
            ) : (
              <div className="price-empty">
                <h3>The price provider returned no daily bars.</h3>
                <p>Reload this ticker after the source recovers.</p>
              </div>
            )}
          </div>
          <div className="research-chart__legend" aria-hidden="true">
            <span><SideMark side="purchase" /> Purchase</span>
            <span><SideMark side="sale" /> Sale</span>
          </div>
        </section>

        <EventDossier
          groups={visibleInspectedGroups}
          index={visibleInspectedIndex}
          currency={data.currency}
          onIndexChange={setInspectedIndex}
        />
      </section>

      {data.events.length === 0 && (
        <section className="no-insiders" role="status">
          <strong>No chartable Form 4 purchases or sales in the past five years.</strong>
          <p>The five-year price chart remains available even when no matching disclosures are shown.</p>
        </section>
      )}

    </main>
  );
}
