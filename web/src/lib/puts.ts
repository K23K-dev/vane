import { requestApi } from "./api";

export interface PutQuote {
  symbol: string;
  strike: number;
  bid: number | null;
  ask: number | null;
  iv: number | null;
  delta: number | null;
  last_price: number | null;
  last_trade_at: string | null;
  trade_iv_estimate?: number | null;
  trade_spot?: number | null;
  trade_dte?: number | null;
  trade_rate?: number | null;
  trade_dividend?: number | null;
  open_interest: number | null;
  volume: number | null;
}

export interface PutChain {
  ticker: string;
  import_scope?: "browser" | "desktop";
  spot: number | null;
  spot_as_of: string | null;
  fetched_at: string;
  quote_as_of: string | null;
  quote_kind?: string | null;
  quote_date?: string | null;
  quote_dte?: number | null;
  quote_issue?: string | null;
  quote_cached?: boolean;
  quote_setup_required?: boolean;
  source: string;
  expirations: string[];
  expiry: string | null;
  dte: number | null;
  puts: PutQuote[];
  warnings: string[];
}

const putsUrl = "/api/puts/QQQ";

export async function loadPuts(expiry: string, signal: AbortSignal, refresh = false, imported = false): Promise<PutChain> {
  const query = new URLSearchParams();
  if (expiry) query.set("expiry", expiry);
  if (refresh) query.set("refresh", "true");
  if (imported) query.set("source", "csv");
  const result = await requestApi(putsUrl + (query.size ? "?" + query : ""), { signal });
  if (!result.ok) throw new Error("The QQQ option chain could not be loaded.");
  return result.json();
}

export async function importPuts(file: File, signal: AbortSignal, expiry?: string): Promise<PutChain> {
  const response = await requestApi(putsUrl + "/import" + (expiry ? "?" + new URLSearchParams({ expiry }) : ""), {
    method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file, signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : "The CSV could not be imported.");
  }
  return response.json();
}

export function positive(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

export function twoSided(quote: Pick<PutQuote, "bid" | "ask">): quote is { bid: number; ask: number } {
  return positive(quote.bid) && positive(quote.ask) && quote.ask >= quote.bid;
}

export function selectStrike(rows: PutQuote[], spot: number | null, symbol: string | null) {
  const selected = rows.find(quote => quote.symbol === symbol);
  if (selected) return selected;
  const quoted = rows.filter(twoSided);
  const traded = rows.filter(quote => positive(quote.last_price) && quote.last_trade_at);
  const candidates = quoted.length ? quoted : traded.length ? traded : rows;
  if (!positive(spot)) return candidates[0];
  return candidates.reduce<PutQuote | undefined>((best, row) =>
    !best || Math.abs(row.strike - spot * 0.95) < Math.abs(best.strike - spot * 0.95) ? row : best, undefined);
}

export function todayEastern(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: "America/New_York",
  }).format(now);
}

export function daysToExpiration(expiry: string, today = todayEastern()) {
  const remaining = (Date.parse(expiry + "T00:00:00Z") - Date.parse(today + "T00:00:00Z")) / 86_400_000;
  return Number.isFinite(remaining) && remaining >= 0 ? remaining : null;
}

export function expiryPnl(strike: number, credit: number, closingSpot: number) {
  return (credit - Math.max(0, strike - closingSpot)) * 100;
}

// Match the historical IV solver's American Jarrow–Rudd tree.
export function americanPut(spot: number, strike: number, days: number, ivPct: number, rate: number, dividend: number): number | null {
  if (![spot, strike, days, ivPct].every(positive) || ivPct > 500 || ![rate, dividend].every(Number.isFinite)) return null;
  const steps = 64;
  const dt = days / 365 / steps;
  const vol = ivPct / 100;
  const jump = vol * Math.sqrt(dt);
  const down = Math.exp((rate - dividend - vol * vol / 2) * dt - jump);
  const ratio = Math.exp(2 * jump);
  const discountHalf = Math.exp(-rate * dt) / 2;
  const prices = Array.from({ length: steps + 1 }, (_, i) => spot * down ** steps * ratio ** i);
  const tree = prices.map(price => Math.max(0, strike - price));
  for (let level = steps; level > 0; level--) {
    for (let i = 0; i < level; i++) {
      prices[i] /= down;
      tree[i] = Math.max(strike - prices[i], discountHalf * (tree[i + 1] + tree[i]));
    }
  }
  return Number.isFinite(tree[0]) ? tree[0] : null;
}
