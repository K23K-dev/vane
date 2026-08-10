export type ChartRange = "1y" | "3y" | "5y" | "max";
export type EventSide = "purchase" | "sale";
export type SideFilter = "purchase" | "sale" | "both";

export interface SearchResult {
  ticker: string;
  companyName: string;
  cik: string;
  exchange?: string;
}

export interface PricePoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface InsiderEvent {
  id: string;
  accessionNumber: string;
  filingUrl: string;
  form: string;
  code: "P" | "S";
  side: EventSide;
  transactionDate: string;
  filingDate: string;
  acceptedAt?: string;
  markerDate: string;
  insiderName: string;
  ownerKeys?: string[];
  role: string;
  securityTitle: string;
  shares?: number;
  price?: number;
  value?: number;
  postTransactionShares?: number;
  ownership?: string;
  natureOfOwnership?: string;
  derivative: boolean;
}

export interface ChartData {
  ticker: string;
  companyName: string;
  cik: string;
  exchange?: string;
  currency: string;
  asOf?: string;
  fetchedAt?: string;
  sources: {
    prices: string;
    insiders: string;
  };
  warnings: string[];
  prices: PricePoint[];
  events: InsiderEvent[];
  totalEventCount: number;
  eventsTruncated: boolean;
}

export interface DiscoverItem {
  id: string;
  ticker: string;
  companyName: string;
  exchange?: string;
  cik: string;
  side: EventSide;
  insiderName: string;
  role: string;
  transactionDateStart: string;
  transactionDateEnd: string;
  filingDate: string;
  acceptedAt?: string;
  value?: number;
  shares?: number;
  price?: number;
  ownership?: string;
  form: string;
  transactionCount: number;
  clusterSize: number;
}

export interface DiscoverData {
  fetchedAt?: string;
  asOf?: string;
  warnings: string[];
  items: DiscoverItem[];
}

type UnknownRecord = Record<string, unknown>;

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
export const CHART_EVENT_LIMIT = 250;

function record(value: unknown): UnknownRecord {
  return value !== null && typeof value === "object" ? (value as UnknownRecord) : {};
}

function first(source: UnknownRecord, keys: string[]): unknown {
  for (const key of keys) {
    const value = source[key];
    if (value !== undefined && value !== null && value !== "") return value;
  }
  return undefined;
}

function stringValue(value: unknown, fallback = ""): string {
  if (typeof value === "string") return value.trim();
  if (typeof value === "number") return String(value);
  return fallback;
}

function stringListValue(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map((item) => stringValue(item)).filter(Boolean);
  }
  const single = stringValue(value);
  return single ? [single] : [];
}

function numberValue(value: unknown): number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value.replaceAll(",", "").replaceAll("$", ""));
    if (Number.isFinite(parsed)) return parsed;
  }
  return undefined;
}

function booleanValue(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "string") return value.toLowerCase() === "true" || value === "1";
  return value === 1;
}

function dateValue(value: unknown): string {
  const text = stringValue(value);
  const match = text.match(/^\d{4}-\d{2}-\d{2}/);
  return match?.[0] ?? text;
}

function normalizeOwnership(value: unknown): string | undefined {
  const text = stringValue(value);
  if (!text) return undefined;
  if (text.toUpperCase() === "D") return "Direct";
  if (text.toUpperCase() === "I") return "Indirect";
  return text;
}

async function fetchJson(path: string, signal?: AbortSignal): Promise<unknown> {
  const response = await fetch(`${API_BASE}${path}`, {
    signal,
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = record(await response.json());
      message = stringValue(first(payload, ["detail", "message", "error"]), message);
    } catch {
      // Keep the status-based message when the response is not JSON.
    }
    throw new Error(message);
  }

  return response.json();
}

function normalizeSearchResult(value: unknown): SearchResult | null {
  const raw = record(value);
  const ticker = stringValue(first(raw, ["ticker", "symbol"])).toUpperCase();
  if (!ticker) return null;

  return {
    ticker,
    companyName: stringValue(first(raw, ["company_name", "companyName", "name"]), ticker),
    cik: stringValue(first(raw, ["cik", "issuer_cik", "issuerCik"])),
    exchange: stringValue(first(raw, ["exchange", "primary_exchange", "primaryExchange"])) || undefined,
  };
}

function normalizePrice(value: unknown): PricePoint | null {
  const raw = record(value);
  const date = dateValue(first(raw, ["date", "time", "timestamp"]));
  const open = numberValue(first(raw, ["open", "adjusted_open", "adjustedOpen"]));
  const high = numberValue(first(raw, ["high", "adjusted_high", "adjustedHigh"]));
  const low = numberValue(first(raw, ["low", "adjusted_low", "adjustedLow"]));
  const close = numberValue(first(raw, ["close", "adjusted_close", "adjustedClose"]));
  if (!date || open === undefined || high === undefined || low === undefined || close === undefined) {
    return null;
  }

  return {
    date,
    open,
    high,
    low,
    close,
    volume: numberValue(first(raw, ["volume", "adjusted_volume", "adjustedVolume"])) ?? 0,
  };
}

function normalizeEvent(value: unknown, index: number): InsiderEvent | null {
  const raw = record(value);
  const rawCode = stringValue(first(raw, ["code", "transaction_code", "transactionCode"])).toUpperCase();
  const code = rawCode === "P" ? "P" : rawCode === "S" ? "S" : null;
  if (!code) return null;

  const transactionDate = dateValue(first(raw, ["transaction_date", "transactionDate", "trade_date", "tradeDate"]));
  const filingDate = dateValue(first(raw, ["filing_date", "filingDate", "filed_at", "filedAt"]));
  const acceptedAt = stringValue(first(raw, ["accepted_at", "acceptedAt", "acceptance_datetime", "acceptanceDateTime"])) || undefined;
  const markerDate = dateValue(first(raw, ["marker_date", "markerDate", "market_known_date", "marketKnownDate"]))
    || dateValue(acceptedAt)
    || filingDate;
  if (!markerDate) return null;

  const shares = numberValue(first(raw, ["shares", "transaction_shares", "transactionShares"]));
  const price = numberValue(first(raw, ["price", "transaction_price", "transactionPrice"]));
  const reportedValue = numberValue(first(raw, ["value", "transaction_value", "transactionValue"]));
  const accessionNumber = stringValue(first(raw, ["accession_number", "accessionNumber", "accession"]));

  return {
    id: stringValue(first(raw, ["id", "event_id", "eventId"]), `${accessionNumber || markerDate}-${index}`),
    accessionNumber,
    filingUrl: stringValue(first(raw, ["filing_url", "filingUrl", "source_url", "sourceUrl", "url"])),
    form: stringValue(first(raw, ["form", "form_type", "formType"]), "4"),
    code,
    side: code === "P" ? "purchase" : "sale",
    transactionDate,
    filingDate: filingDate || dateValue(acceptedAt),
    acceptedAt,
    markerDate,
    insiderName: stringValue(first(raw, ["insider_name", "insiderName", "reporting_owner", "reportingOwner"]), "Unknown insider"),
    ownerKeys: stringListValue(first(raw, ["owner_keys", "ownerKeys", "owner_key", "ownerKey"])),
    role: stringValue(first(raw, ["role", "officer_title", "officerTitle", "relationship"]), "Role not reported"),
    securityTitle: stringValue(first(raw, ["security_title", "securityTitle"]), "Common stock"),
    shares,
    price,
    value: reportedValue ?? (shares !== undefined && price !== undefined ? Math.abs(shares * price) : undefined),
    postTransactionShares: numberValue(first(raw, ["post_transaction_shares", "postTransactionShares", "shares_owned_following_transaction"])),
    ownership: normalizeOwnership(first(raw, ["ownership", "ownership_type", "ownershipType", "direct_or_indirect"])),
    natureOfOwnership: stringValue(first(raw, ["nature_of_ownership", "natureOfOwnership"])) || undefined,
    derivative: booleanValue(first(raw, ["derivative", "is_derivative", "isDerivative"])),
  };
}

function normalizeDiscoverItem(value: unknown): DiscoverItem | null {
  const raw = record(value);
  const id = stringValue(first(raw, ["id"]));
  const ticker = stringValue(first(raw, ["ticker", "symbol"])).toUpperCase();
  const companyName = stringValue(first(raw, ["company_name", "companyName", "name"]));
  const insiderName = stringValue(first(raw, ["insider_name", "insiderName", "reporting_owner", "reportingOwner"]));
  const rawSide = stringValue(first(raw, ["side", "code", "transaction_code", "transactionCode"])).toLowerCase();
  const side = rawSide === "purchase" || rawSide === "p"
    ? "purchase"
    : rawSide === "sale" || rawSide === "s"
      ? "sale"
      : null;

  if (!id || !ticker || !companyName || !insiderName || !side) return null;

  return {
    id,
    ticker,
    companyName,
    exchange: stringValue(first(raw, ["exchange", "primary_exchange", "primaryExchange"])) || undefined,
    cik: stringValue(first(raw, ["cik", "issuer_cik", "issuerCik"])),
    side,
    insiderName,
    role: stringValue(first(raw, ["role", "officer_title", "officerTitle", "relationship"]), "Role not reported"),
    transactionDateStart: dateValue(first(raw, [
      "transaction_date_start",
      "transactionDateStart",
      "transaction_date",
      "transactionDate",
      "trade_date",
      "tradeDate",
    ])),
    transactionDateEnd: dateValue(first(raw, [
      "transaction_date_end",
      "transactionDateEnd",
      "transaction_date",
      "transactionDate",
      "trade_date",
      "tradeDate",
    ])),
    filingDate: dateValue(first(raw, ["filing_date", "filingDate", "filed_at", "filedAt"])),
    acceptedAt: stringValue(first(raw, ["accepted_at", "acceptedAt", "acceptance_datetime", "acceptanceDateTime"])) || undefined,
    value: numberValue(first(raw, ["value", "combined_value", "combinedValue"])),
    shares: numberValue(first(raw, ["shares", "combined_shares", "combinedShares"])),
    price: numberValue(first(raw, ["price", "weighted_price", "weightedPrice", "average_price", "averagePrice"])),
    ownership: normalizeOwnership(first(raw, ["ownership", "ownership_type", "ownershipType", "direct_or_indirect"])),
    form: stringValue(first(raw, ["form", "form_type", "formType"]), "4"),
    transactionCount: Math.max(1, Math.floor(numberValue(first(raw, ["transaction_count", "transactionCount"])) ?? 1)),
    clusterSize: Math.max(1, Math.floor(numberValue(first(raw, ["cluster_size", "clusterSize"])) ?? 1)),
  };
}

export async function searchTickers(query: string, signal?: AbortSignal): Promise<SearchResult[]> {
  const trimmed = query.trim();
  if (!trimmed) return [];
  const payload = record(await fetchJson(`/api/search?q=${encodeURIComponent(trimmed)}`, signal));
  const results = first(payload, ["results", "items", "securities"]);
  return (Array.isArray(results) ? results : [])
    .map(normalizeSearchResult)
    .filter((item): item is SearchResult => item !== null);
}

export async function getDiscoverData(
  side: SideFilter,
  signal?: AbortSignal,
): Promise<DiscoverData> {
  const query = new URLSearchParams({ side, sort: "latest" });
  const payload = record(await fetchJson(`/api/discover?${query.toString()}`, signal));
  const itemValues = first(payload, ["items", "disclosures", "events"]);

  return {
    fetchedAt: stringValue(first(payload, ["fetched_at", "fetchedAt"])) || undefined,
    asOf: stringValue(first(payload, ["as_of", "asOf"])) || undefined,
    warnings: (Array.isArray(payload.warnings) ? payload.warnings : [])
      .map((item) => stringValue(item))
      .filter(Boolean),
    items: (Array.isArray(itemValues) ? itemValues : [])
      .map(normalizeDiscoverItem)
      .filter((item): item is DiscoverItem => item !== null),
  };
}

export async function getChartData(
  ticker: string,
  range: ChartRange,
  signal?: AbortSignal,
): Promise<ChartData> {
  const payload = record(await fetchJson(`/api/chart/${encodeURIComponent(ticker.toUpperCase())}?range=${range}`, signal));
  const sourceRecord = record(first(payload, ["sources", "source"]));
  const priceValues = first(payload, ["prices", "price_history", "priceHistory", "bars"]);
  const eventValues = first(payload, ["events", "transactions", "insider_events", "insiderEvents"]);

  const prices = (Array.isArray(priceValues) ? priceValues : [])
    .map(normalizePrice)
    .filter((item): item is PricePoint => item !== null)
    .sort((a, b) => a.date.localeCompare(b.date));
  const normalizedEvents = (Array.isArray(eventValues) ? eventValues : [])
    .map(normalizeEvent)
    .filter((item): item is InsiderEvent => item !== null)
    .sort((a, b) => (
      b.markerDate.localeCompare(a.markerDate)
      || (b.acceptedAt ?? "").localeCompare(a.acceptedAt ?? "")
      || b.id.localeCompare(a.id)
    ));
  const reportedEventCount = numberValue(first(payload, ["total_event_count", "totalEventCount"]));
  const totalEventCount = Math.max(
    normalizedEvents.length,
    Math.floor(reportedEventCount ?? normalizedEvents.length),
  );
  const events = normalizedEvents.slice(0, CHART_EVENT_LIMIT);
  const eventsTruncated = booleanValue(first(payload, ["events_truncated", "eventsTruncated"]))
    || totalEventCount > events.length
    || normalizedEvents.length > events.length;

  return {
    ticker: stringValue(first(payload, ["ticker", "symbol"]), ticker).toUpperCase(),
    companyName: stringValue(first(payload, ["company_name", "companyName", "name"]), ticker.toUpperCase()),
    cik: stringValue(first(payload, ["cik", "issuer_cik", "issuerCik"])),
    exchange: stringValue(first(payload, ["exchange", "primary_exchange", "primaryExchange"])) || undefined,
    currency: stringValue(first(payload, ["currency"]), "USD"),
    asOf: stringValue(first(payload, ["as_of", "asOf"])) || undefined,
    fetchedAt: stringValue(first(payload, ["fetched_at", "fetchedAt"])) || undefined,
    sources: {
      prices: stringValue(first(sourceRecord, ["prices", "price"]), "Price provider"),
      insiders: stringValue(first(sourceRecord, ["insiders", "insider", "filings"]), "SEC EDGAR"),
    },
    warnings: (Array.isArray(payload.warnings) ? payload.warnings : []).map((item) => stringValue(item)).filter(Boolean),
    prices,
    events,
    totalEventCount,
    eventsTruncated,
  };
}
