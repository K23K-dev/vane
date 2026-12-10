type EventSide = "purchase" | "sale";
export type SideFilter = "purchase" | "sale" | "both";

export interface DiscoverItem {
  id: string;
  filingUrl?: string;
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
const loginViews = new Set(["market", "puts", "earnings", "discover"]);
let signInPending = false;

export async function requestApi(path: string, init: RequestInit): Promise<Response> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, init);
  if (response.status !== 401 || response.headers.get("X-Disclosed-Login") !== "required" || signInPending) {
    return response;
  }

  const page = window.location;
  if (page.pathname.replace(/\/$/, "") === "/api/sign-in" || new URL(url, page.href).origin !== page.origin
      || (response.url && new URL(response.url).origin !== page.origin)) return response;

  const params = new URLSearchParams(page.search);
  let view = params.get("view") ?? "market";
  if (view === "market" && page.hash === "#earnings") view = "earnings";
  if (params.has("ticker") || !loginViews.has(view)) view = "market";
  signInPending = true;
  page.replace(`/api/sign-in?view=${view}`);
  return response;
}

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

function numberValue(value: unknown): number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value.replaceAll(",", "").replaceAll("$", ""));
    if (Number.isFinite(parsed)) return parsed;
  }
  return undefined;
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

export async function fetchJson(path: string, signal?: AbortSignal): Promise<unknown> {
  const response = await requestApi(path, {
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

  const filingUrl = stringValue(first(raw, ["filing_url", "filingUrl"]));
  return {
    id,
    filingUrl: filingUrl.startsWith("https://www.sec.gov/Archives/edgar/data/") ? filingUrl : undefined,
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
