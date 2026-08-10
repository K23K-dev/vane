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

function TapeRow({ item, onOpenTicker }: { item: DiscoverItem; onOpenTicker: (ticker: string) => void }) {
  const sideLabel = disclosureLabel(item);
  const accessibleValue = item.value === undefined ? "value not reported" : formatMoney(item.value);

  return (
    <li className={`discover-row discover-row--${item.side}`}>
      <button
        type="button"
        onClick={() => onOpenTicker(item.ticker)}
        aria-label={`${sideLabel} by ${item.insiderName} at ${item.ticker}, ${accessibleValue}. Open ${item.ticker} research.`}
      >
        <span className={`discover-row__side discover-row__side--${item.side}`} aria-hidden="true">
          {item.side === "purchase" ? "P" : "S"}
        </span>

        <span className="discover-row__issuer">
          <span className="discover-row__ticker">{item.ticker}</span>
          <span>{item.companyName}</span>
        </span>

        <span className="discover-row__insider">
          <strong>{item.insiderName}</strong>
          <span>{item.role}{item.ownership ? ` · ${item.ownership}` : ""}</span>
        </span>

        <span className="discover-row__dates">
          <span><b>Filed</b> {formatDate(item.filingDate)}</span>
          <span><b>Traded</b> {tradeDateSpan(item)}</span>
        </span>

        <span className="discover-row__amount">
          <strong>{formatMoney(item.value)}</strong>
          <span>{transactionSummary(item)}</span>
        </span>

        <span className={`discover-row__cluster discover-row__cluster--${item.side}`}>
          {sideLabel}
        </span>

        <svg className="discover-row__arrow" aria-hidden="true" viewBox="0 0 20 20">
          <path d="M4 10h11M11 6l4 4-4 4" />
        </svg>
      </button>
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
  onOpenTicker,
  onRetry,
}: {
  data: DiscoverData | null;
  status: DiscoverStatus;
  error: string;
  side: SideFilter;
  onSideChange: (side: SideFilter) => void;
  onOpenTicker: (ticker: string) => void;
  onRetry: () => void;
}) {
  const itemCount = data?.items.length ?? 0;

  return (
    <main className="discover-page">
      <section className="discover-intro" aria-labelledby="discover-heading">
        <div>
          <p className="discover-intro__eyebrow">Market disclosure tape</p>
          <h1 id="discover-heading">Insider activity,<br /><span>as it becomes public.</span></h1>
        </div>
        <div className="discover-intro__brief">
          <p>Grouped Form 4 purchases and sales across U.S. issuers.</p>
          {data?.asOf && <span>As of {formatDate(data.asOf)}</span>}
        </div>
      </section>

      <section className="discover-tape" aria-labelledby="discover-tape-heading" aria-busy={status === "loading"}>
        <header className="discover-tape__toolbar">
          <div>
            <span className="discover-tape__pulse" aria-hidden="true" />
            <div>
              <h2 id="discover-tape-heading">Public filings</h2>
              <p>{status === "ready" ? `${itemCount} insider disclosure${itemCount === 1 ? "" : "s"}` : "SEC Form 4 activity"}</p>
            </div>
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
            <span aria-hidden="true">!</span>
            <div>
              <h3>Market activity could not be loaded.</h3>
              <p>{error}</p>
            </div>
            <button type="button" onClick={onRetry}>Try again</button>
          </div>
        )}

        {status === "ready" && data && data.items.length === 0 && (
          <div className="discover-state">
            <span aria-hidden="true">0</span>
            <div>
              <h3>No disclosures match this view.</h3>
              <p>Choose another transaction type.</p>
            </div>
          </div>
        )}

        {status === "ready" && data && data.items.length > 0 && (
          <>
            <div className="discover-tape__labels" aria-hidden="true">
              <span>Side</span>
              <span>Issuer</span>
              <span>Reporting insider</span>
              <span>Dates</span>
              <span>Reported value</span>
              <span>Disclosure</span>
            </div>
            <ol className="discover-list">
              {data.items.map((item) => (
                <TapeRow item={item} onOpenTicker={onOpenTicker} key={item.id} />
              ))}
            </ol>
          </>
        )}
      </section>
    </main>
  );
}
