import type {
  DiscoverData,
  DiscoverItem,
  SideFilter,
} from "../lib/api";
import {
  formatDate,
  formatMoney,
  formatNumber,
  formatPrice,
} from "../lib/format";
import "./Discover.css";

export type DiscoverStatus = "loading" | "ready" | "error";

const SIDE_FILTERS: { label: string; value: SideFilter }[] = [
  { label: "Both", value: "both" },
  { label: "Purchases", value: "purchase" },
  { label: "Sales", value: "sale" },
];

function disclosureLabel(item: DiscoverItem) {
  const side = item.side === "purchase" ? "Purchase" : "Sale";
  return item.clusterSize > 1
    ? `Cluster ${side.toLowerCase()} · ${item.clusterSize} insiders`
    : side;
}

function transactionSummary(item: DiscoverItem) {
  const transactions = `${item.transactionCount} transaction${item.transactionCount === 1 ? "" : "s"}`;
  const shares = item.shares === undefined ? "shares not reported" : `${formatNumber(item.shares)} shares`;
  const price = item.price === undefined
    ? "price not reported"
    : item.transactionCount > 1
      ? `avg ${formatPrice(item.price)}`
      : `at ${formatPrice(item.price)}`;
  return `${transactions} · ${shares} · ${price}`;
}

function tradeDateSpan(item: DiscoverItem) {
  if (!item.transactionDateStart && !item.transactionDateEnd) return "—";
  if (!item.transactionDateEnd || item.transactionDateStart === item.transactionDateEnd) {
    return formatDate(item.transactionDateStart || item.transactionDateEnd);
  }
  return `${formatDate(item.transactionDateStart)} – ${formatDate(item.transactionDateEnd)}`;
}

function TapeRow({ item }: { item: DiscoverItem }) {
  const sideLabel = disclosureLabel(item);
  const accessibleValue = item.value === undefined ? "value not reported" : formatMoney(item.value);
  const Row = item.filingUrl ? "a" : "div";

  return (
    <li className={`discover-row discover-row--${item.side}`}>
      <Row
        className="discover-row__body"
        {...(item.filingUrl && {
          href: item.filingUrl,
          target: "_blank",
          rel: "noreferrer",
          "aria-label": `${sideLabel} by ${item.insiderName} at ${item.ticker}, ${accessibleValue}. Open SEC filing.`,
        })}
      >
        <span className="discover-row__issuer">
          <span className="discover-row__ticker">{item.ticker}</span>
          <span className="discover-row__detail">{item.companyName}</span>
        </span>

        <span className="discover-row__insider">
          <strong>{item.insiderName}</strong>
          <span className="discover-row__detail">{item.role}{item.ownership ? ` · ${item.ownership}` : ""}</span>
        </span>

        <span className="discover-row__transaction">
          <span className="discover-side">
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d={item.side === "purchase" ? "M3 11 12 3.5M5.5 3.5H12v6.5" : "M3 5l9 7.5M5.5 12.5H12V6"} />
            </svg>
            {item.side === "purchase" ? "Purchase" : "Sale"}
          </span>
          {item.clusterSize > 1 && <span className="discover-row__detail">{item.clusterSize} insiders</span>}
        </span>

        <span className="discover-row__dates">
          <span><b>Filed</b> <time>{formatDate(item.filingDate)}</time></span>
          <span className="discover-row__detail"><b>Traded</b> <time>{tradeDateSpan(item)}</time></span>
        </span>

        <span className="discover-row__amount">
          <strong>{formatMoney(item.value)}</strong>
          <span className="discover-row__detail">{transactionSummary(item)}</span>
        </span>

        {item.filingUrl && <svg className="discover-row__arrow" aria-hidden="true" viewBox="0 0 20 20">
          <path d="m5 15 10-10M5 5h10v10" />
        </svg>}
      </Row>
    </li>
  );
}

function LoadingTape() {
  return (
    <div className="discover-loading" role="status" aria-live="polite">
      <p>Loading market activity</p>
      <div aria-hidden="true">
        {Array.from({ length: 7 }, (_, index) => (
          <span key={index}>
            <i />
            <i />
            <i />
            <i />
          </span>
        ))}
      </div>
    </div>
  );
}

export default function Discover({
  data,
  status,
  error,
  side,
  onSideChange,
  onRetry,
}: {
  data: DiscoverData | null;
  status: DiscoverStatus;
  error: string;
  side: SideFilter;
  onSideChange: (side: SideFilter) => void;
  onRetry: () => void;
}) {
  return (
    <main className="discover-page">
      <section className="discover-intro" aria-labelledby="discover-heading">
        <h1 id="discover-heading">Insider activity</h1>
      </section>

      <section className="discover-tape" aria-labelledby="discover-tape-heading" aria-busy={status === "loading"}>
        <header className="discover-tape__toolbar">
          <div>
            <svg className="discover-tape__file" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8.5L13.5 3Z"/><path d="M13 3v6h6M8.5 13h7M8.5 16.5h4.5"/></svg>
            <h2 id="discover-tape-heading">Form 4 filings</h2>
          </div>

          <div className="discover-controls">
            <div className="discover-control" role="group" aria-label="Transaction type">
              {SIDE_FILTERS.map((item) => (
                <button
                  type="button"
                  key={item.value}
                  aria-pressed={side === item.value}
                  onClick={() => onSideChange(item.value)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </header>

        {status === "loading" && <LoadingTape />}

        {status === "error" && (
          <div className="discover-state discover-state--error" role="alert">
            <div>
              <h3>Market activity could not be loaded.</h3>
              <p>{error}</p>
            </div>
            <button type="button" onClick={onRetry}>Try again</button>
          </div>
        )}

        {status === "ready" && data && data.items.length === 0 && (
          <div className="discover-state">
            <div>
              <h3>No disclosures match this view.</h3>
            </div>
          </div>
        )}

        {status === "ready" && data && data.items.length > 0 && (
          <>
            <div className="discover-tape__labels" aria-hidden="true">
              <span>Issuer</span>
              <span>Reporting insider</span>
              <span>Transaction</span>
              <span>Dates</span>
              <span>Reported value</span>
            </div>
            <ol className="discover-list">
              {data.items.map((item) => (
                <TapeRow item={item} key={item.id} />
              ))}
            </ol>
          </>
        )}
      </section>
    </main>
  );
}
