import { useEffect, useMemo, useState } from "react";
import PriceChart from "./components/PriceChart";
import SearchBox from "./components/SearchBox";
import {
  getChartData,
  type ChartData,
  type ChartRange,
  type InsiderEvent,
  type SideFilter,
} from "./lib/api";
import { disclosureLag, formatDate, formatDateTime, formatMoney, formatNumber, formatPrice } from "./lib/format";

const FILTERS: { label: string; value: SideFilter }[] = [
  { label: "Purchases", value: "purchase" },
  { label: "Sales", value: "sale" },
  { label: "Both", value: "both" },
];

const RANGES: { label: string; value: ChartRange }[] = [
  { label: "1Y", value: "1y" },
  { label: "3Y", value: "3y" },
  { label: "5Y", value: "5y" },
  { label: "Max", value: "max" },
];

type LoadStatus = "idle" | "loading" | "ready" | "error";

function SideMark({ side }: { side: InsiderEvent["side"] }) {
  return <span className={`side-mark side-mark--${side}`}>{side === "purchase" ? "P" : "S"}</span>;
}

function EventDetail({
  events,
  index,
  currency,
  onIndexChange,
}: {
  events: InsiderEvent[];
  index: number;
  currency: string;
  onIndexChange: (index: number) => void;
}) {
  const event = events[index];
  if (!event) {
    return (
      <aside className="event-detail event-detail--empty">
        <svg aria-hidden="true" viewBox="0 0 56 56">
          <path d="M9 45V11h38v34H9Z" />
          <path d="M16 20h24M16 28h24M16 36h14" />
        </svg>
        <h3>Inspect a disclosure</h3>
        <p>Hover a chart marker, choose a tape tick, or open a row in the ledger.</p>
      </aside>
    );
  }

  const filedAt = event.acceptedAt ?? event.filingDate;
  return (
    <aside className={`event-detail event-detail--${event.side}`} aria-live="polite">
      <div className="event-detail__head">
        <div className="event-detail__side"><SideMark side={event.side} /> {event.side}</div>
        {events.length > 1 && (
          <div className="event-detail__pager" aria-label="Transactions on this disclosure date">
            <button type="button" onClick={() => onIndexChange((index - 1 + events.length) % events.length)} aria-label="Previous transaction">←</button>
            <span>{index + 1}/{events.length}</span>
            <button type="button" onClick={() => onIndexChange((index + 1) % events.length)} aria-label="Next transaction">→</button>
          </div>
        )}
      </div>

      <h3>{event.insiderName}</h3>
      <p className="event-detail__role">{event.role}</p>
      <div className="event-detail__value">
        <span>Transaction value</span>
        <strong>{formatMoney(event.value, currency)}</strong>
      </div>
      <dl className="event-detail__grid">
        <div><dt>Shares</dt><dd>{formatNumber(event.shares, 3)}</dd></div>
        <div><dt>Price</dt><dd>{formatPrice(event.price, currency)}</dd></div>
        <div><dt>Trade date</dt><dd>{formatDate(event.transactionDate)}</dd></div>
        <div><dt>Filed / accepted</dt><dd>{formatDateTime(filedAt)}</dd></div>
        <div><dt>Disclosure lag</dt><dd>{disclosureLag(event.transactionDate, event.filingDate)}</dd></div>
        <div><dt>Ownership</dt><dd>{event.ownership ?? "Not reported"}</dd></div>
      </dl>
      {event.natureOfOwnership && <p className="event-detail__nature">{event.natureOfOwnership}</p>}
      {event.filingUrl ? (
        <a className="filing-link" href={event.filingUrl} target="_blank" rel="noreferrer">
          Open SEC filing
          <svg aria-hidden="true" viewBox="0 0 16 16"><path d="M6 3h7v7M13 3 5 11M11 9v4H3V5h4" /></svg>
        </a>
      ) : (
        <span className="filing-link filing-link--disabled">Source link unavailable</span>
      )}
    </aside>
  );
}

function FilingLedger({
  events,
  currency,
  filter,
  onInspect,
}: {
  events: InsiderEvent[];
  currency: string;
  filter: SideFilter;
  onInspect: (events: InsiderEvent[]) => void;
}) {
  return (
    <section className="ledger" aria-labelledby="ledger-title">
      <div className="ledger__head">
        <h2 id="ledger-title">Filing history</h2>
      </div>
      {events.length ? (
        <div className="ledger__scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Insider / role</th>
                <th scope="col">Side</th>
                <th scope="col">Shares</th>
                <th scope="col">Price</th>
                <th scope="col">Value</th>
                <th scope="col">Trade date</th>
                <th scope="col">Filed / accepted</th>
                <th scope="col"><span className="sr-only">Source</span></th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td>
                    <button type="button" className="ledger__person" onClick={() => onInspect([event])}>
                      <strong>{event.insiderName}</strong>
                      <span>{event.role}</span>
                    </button>
                  </td>
                  <td><span className={`ledger__side ledger__side--${event.side}`}><SideMark side={event.side} />{event.side}</span></td>
                  <td>{formatNumber(event.shares, 3)}</td>
                  <td>{formatPrice(event.price, currency)}</td>
                  <td className="ledger__value">{formatMoney(event.value, currency)}</td>
                  <td>{formatDate(event.transactionDate)}</td>
                  <td>{formatDateTime(event.acceptedAt ?? event.filingDate)}</td>
                  <td>
                    {event.filingUrl && (
                      <a href={event.filingUrl} target="_blank" rel="noreferrer" aria-label={`Open SEC filing for ${event.insiderName}`}>
                        ↗
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="ledger__empty">
          <p>No chartable {filter === "both" ? "purchase or sale" : filter} disclosures match this view.</p>
          <span>Try another range or filter, and check any data note for a source limitation.</span>
        </div>
      )}
    </section>
  );
}

function LoadingState({ ticker }: { ticker: string }) {
  return (
    <div className="loading-state" role="status">
      <div className="loading-state__line"><span /></div>
      <span className="eyebrow">Building disclosure tape</span>
      <h2>{ticker}</h2>
      <p>Joining adjusted daily prices with public Form 4 purchases and sales.</p>
      <div className="loading-state__chart" aria-hidden="true">
        {Array.from({ length: 28 }, (_, index) => <i key={index} style={{ height: `${24 + ((index * 17) % 68)}%` }} />)}
      </div>
    </div>
  );
}

function EmptyState({ onExample }: { onExample: (ticker: string) => void }) {
  return (
    <main className="empty-state">
      <div className="empty-state__copy">
        <h1>Read the filing trail,<br />on the tape.</h1>
        <p>Search a U.S. stock to place reported insider purchases and sales on adjusted daily price history.</p>
        <div className="empty-state__examples">
          <span>Try</span>
          {(["AAPL", "NVDA", "JPM"] as const).map((ticker) => (
            <button type="button" onClick={() => onExample(ticker)} key={ticker}>{ticker} ↗</button>
          ))}
        </div>
      </div>
      <div className="empty-state__diagram" aria-hidden="true">
        <div className="empty-state__axis" />
        <span className="empty-state__candle empty-state__candle--1" />
        <span className="empty-state__candle empty-state__candle--2" />
        <span className="empty-state__candle empty-state__candle--3" />
        <span className="empty-state__candle empty-state__candle--4" />
        <span className="empty-state__marker empty-state__marker--purchase">P</span>
        <span className="empty-state__marker empty-state__marker--sale">S</span>
      </div>
    </main>
  );
}

export default function App() {
  const initialTicker = new URLSearchParams(window.location.search).get("ticker")?.toUpperCase() ?? "";
  const [ticker, setTicker] = useState(initialTicker);
  const [range, setRange] = useState<ChartRange>("1y");
  const [filter, setFilter] = useState<SideFilter>("both");
  const [status, setStatus] = useState<LoadStatus>(initialTicker ? "loading" : "idle");
  const [data, setData] = useState<ChartData | null>(null);
  const [error, setError] = useState("");
  const [retryVersion, setRetryVersion] = useState(0);
  const [inspectedEvents, setInspectedEvents] = useState<InsiderEvent[]>([]);
  const [inspectedIndex, setInspectedIndex] = useState(0);

  useEffect(() => {
    if (!ticker) return;
    const controller = new AbortController();
    setStatus("loading");
    setError("");
    getChartData(ticker, range, controller.signal)
      .then((nextData) => {
        setData(nextData);
        setStatus("ready");
        const url = new URL(window.location.href);
        url.searchParams.set("ticker", nextData.ticker);
        window.history.replaceState({}, "", url);
      })
      .catch((reason) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setStatus("error");
        setError(reason instanceof Error ? reason.message : "This filing tape could not be loaded");
      });
    return () => controller.abort();
  }, [ticker, range, retryVersion]);

  const filteredEvents = useMemo(() => {
    if (!data) return [];
    return filter === "both" ? data.events : data.events.filter((event) => event.side === filter);
  }, [data, filter]);

  useEffect(() => {
    setInspectedEvents(filteredEvents.slice(0, 1));
    setInspectedIndex(0);
  }, [filteredEvents]);

  function inspect(events: InsiderEvent[]) {
    setInspectedEvents(events);
    setInspectedIndex(0);
  }

  function selectTicker(nextTicker: string) {
    const normalized = nextTicker.trim().toUpperCase();
    if (!normalized) return;
    setTicker(normalized);
    if (normalized === ticker) setRetryVersion((version) => version + 1);
  }

  const latestPrice = data?.prices.at(-1);
  const firstPrice = data?.prices[0];
  const rangeChange = latestPrice && firstPrice ? ((latestPrice.close / firstPrice.close) - 1) * 100 : undefined;
  const userWarnings = data?.warnings.filter((warning) => !warning.startsWith("Set SEC_USER_AGENT")) ?? [];
  const showLoading = status === "loading";

  return (
    <div className="app-shell">
      <header className="site-header">
        <a className="wordmark" href="/" aria-label="Form 4 Tape home">
          <span>FORM 4</span>
          <strong>TAPE</strong>
        </a>
        <SearchBox onSelect={selectTicker} currentTicker={ticker} />
      </header>

      {status === "idle" && <EmptyState onExample={selectTicker} />}
      {showLoading && <LoadingState ticker={ticker} />}

      {status === "error" && (
        <main className="error-state" role="alert">
          <span className="error-state__code">DATA / UNAVAILABLE</span>
          <h1>{ticker} could not be drawn.</h1>
          <p>{error}</p>
          <div>
            <button type="button" onClick={() => setRetryVersion((version) => version + 1)}>Try again</button>
            <span>Check the ticker or confirm both data sources are reachable.</span>
          </div>
        </main>
      )}

      {data && status === "ready" && (
        <main className="workspace">
          <section className="instrument-head">
            <div className="instrument-head__identity">
              <span className="instrument-head__ticker">{data.ticker}</span>
              <div>
                <h1>{data.companyName}</h1>
              </div>
            </div>
            <div
              className="instrument-head__quote"
              title={`Adjusted close${data.asOf ? ` as of ${formatDate(data.asOf)}` : ""}`}
            >
              <strong>{formatPrice(latestPrice?.close, data.currency)}</strong>
              {rangeChange !== undefined && <em className={rangeChange >= 0 ? "positive" : "negative"}>{rangeChange >= 0 ? "+" : ""}{rangeChange.toFixed(1)}% / {RANGES.find((item) => item.value === range)?.label}</em>}
            </div>
            <div className="instrument-head__ranges" aria-label="Chart range">
              {RANGES.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  aria-pressed={range === item.value}
                  onClick={() => setRange(item.value)}
                >{item.label}</button>
              ))}
            </div>
          </section>

          <section className="workbench" aria-label={`${data.ticker} price and insider activity`}>
            <div className="workbench__toolbar">
              <h2>Insider activity</h2>
              <div className="side-filter" aria-label="Transaction type">
                {FILTERS.map((item) => (
                  <button
                    type="button"
                    key={item.value}
                    aria-pressed={filter === item.value}
                    onClick={() => setFilter(item.value)}
                  >
                    {item.value !== "both" && <span className={`filter-dot filter-dot--${item.value}`} />}
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="workbench__body">
              <div className="workbench__chart">
                {data.prices.length ? (
                  <PriceChart prices={data.prices} events={filteredEvents} currency={data.currency} onInspect={inspect} />
                ) : (
                  <div className="price-empty">
                    <h2>The price provider returned no daily bars.</h2>
                    <p>Try another range or reload this ticker after the source recovers.</p>
                  </div>
                )}
              </div>
              <EventDetail events={inspectedEvents} index={inspectedIndex} currency={data.currency} onIndexChange={setInspectedIndex} />
            </div>

            {data.events.length === 0 && (
              <div className="no-insiders" role="status">
                <span>0</span>
                <div>
                  <strong>No chartable Form 4 purchases or sales in this range.</strong>
                  <p>The price chart remains available. A data note will say if an ambiguous filing overlay was withheld.</p>
                </div>
              </div>
            )}
          </section>

          {userWarnings.length > 0 && (
            <section className="data-warnings" aria-label="Data warnings">
              <span>Data note</span>
              <ul>{userWarnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
            </section>
          )}

          <FilingLedger events={filteredEvents} currency={data.currency} filter={filter} onInspect={inspect} />

          <footer className="data-footer">
            <p>Adjusted price history from <strong>Yahoo Finance</strong>. Insider filings from <strong>SEC EDGAR</strong>.</p>
          </footer>
        </main>
      )}
    </div>
  );
}
