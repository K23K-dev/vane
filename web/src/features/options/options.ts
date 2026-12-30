import { fetchJson } from "../../lib/api";
import { money, todayEastern } from "../../lib/format";

export type OptionSide = "put" | "call";

export interface StrikeMetrics {
  strike: number;
  call_iv: number | null;
  put_iv: number | null;
  call_volume: number | null;
  put_volume: number | null;
  call_oi: number | null;
  put_oi: number | null;
}

export interface ChainAnalytics {
  move: { strike: number; premium: number; lower: number; upper: number } | null;
  strikes: StrikeMetrics[];
}

const fractionalStrike = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 3,
});

// OCC strikes have thousandth-dollar precision, including adjusted contracts.
export const strikePrice = (strike: number) => Number.isInteger(strike) ? money(strike, 0)
  : Number.isFinite(strike) ? fractionalStrike.format(strike) : "—";

export interface OptionQuote {
  symbol: string;
  strike: number;
  bid: number | null;
  ask: number | null;
  iv: number | null;
  last_price: number | null;
  last_trade_at: string | null;
  trade_iv_estimate?: number | null;
}

interface ChainInfo {
  ticker: string;
  spot: number | null;
  fetched_at: string;
  quote_as_of: string | null;
  quote_kind?: string | null;
  quote_date?: string | null;
  quote_issue?: string | null;
  quote_cached?: boolean;
  refresh_after?: string;
  analytics?: ChainAnalytics | null;
  expirations: string[];
  expiry: string | null;
  dte: number | null;
}

export type OptionChain = ChainInfo & { side: OptionSide; rows: OptionQuote[] };
export type PutChain = ChainInfo & { puts: OptionQuote[]; calls?: never };
export type CallChain = ChainInfo & { calls: OptionQuote[]; puts?: never };

export async function loadChain(
  side: OptionSide, ticker: string, expiry: string, signal: AbortSignal, mode: "normal" | "refresh" | "saved" = "normal",
): Promise<OptionChain> {
  const query = new URLSearchParams();
  if (expiry) query.set("expiry", expiry);
  if (mode === "refresh") query.set("refresh", "true");
  const path = "/api/" + side + "s/" + encodeURIComponent(ticker) + (mode === "saved" ? "/saved" : "");
  const url = path + (query.size ? "?" + query : "");
  const { calls, puts, ...chain } = await fetchJson<PutChain | CallChain>(url, signal);
  const rows = side === "call" ? calls : puts;
  if (chain.ticker !== ticker || !Array.isArray(rows)) throw new Error("Mismatched option chain.");
  if (rows.length && (!chain.expiry || (expiry && chain.expiry !== expiry)
    || daysToExpiration(chain.expiry) === null || !chain.expirations.includes(chain.expiry)
    || chain.dte == null || chain.dte < 0)) throw new Error("Invalid option expiration.");
  return { ...chain, rows, side };
}

export function positive(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

export function twoSided(quote: Pick<OptionQuote, "bid" | "ask">): quote is { bid: number; ask: number } {
  return positive(quote.bid) && positive(quote.ask) && quote.ask >= quote.bid;
}

export function closestStrikeIndex(rows: readonly {strike: number}[], target: number) {
  return rows.reduce((best, row, i) =>
    Math.abs(row.strike - target) < Math.abs(rows[best].strike - target) ? i : best, 0);
}

export function selectStrike(rows: OptionQuote[], spot: number | null, symbol: string | null, side: OptionSide = "put"): OptionQuote | undefined {
  // Pick a default only when the user has no selection for this expiry.
  if (symbol !== null) return rows.find(quote => quote.symbol === symbol);
  const quoted = rows.filter(twoSided);
  const priced = quoted.length ? quoted : rows.filter(quote => positive(quote.last_price) && quote.last_trade_at);
  const candidates = priced.length ? priced : rows;
  if (!positive(spot)) return candidates[0];
  const target = spot * (side === "call" ? 1.05 : 0.95);
  return candidates[closestStrikeIndex(candidates, target)];
}

export function daysToExpiration(expiry: string, today = todayEastern()) {
  const remaining = (Date.parse(expiry + "T00:00:00Z") - Date.parse(today + "T00:00:00Z")) / 86_400_000;
  return Number.isFinite(remaining) && remaining >= 0 ? remaining : null;
}

// For a cash-secured put the reserved cash is strike × 100. A covered call
// starts with 100 shares at their cost basis. Both cap share value at the strike.
export function expirationPosition(strike: number, credit: number, shareCost = strike) {
  // Remove subtraction noise at the payoff boundaries without rounding midpoint fills.
  const cost = shareCost - credit;
  const tolerance = 2 * Number.EPSILON * Math.max(shareCost, credit, strike);
  const netCost = Math.abs(cost - strike) <= tolerance ? strike : Math.abs(cost) <= tolerance ? 0 : cost;
  const pnlAt = (price: number) => (Math.min(price, strike) - netCost) * 100;
  return {
    pnlAt,
    breakeven: netCost >= 0 && netCost <= strike ? netCost : null,
    bestPnl: pnlAt(strike),
    maxLoss: Math.max(0, -pnlAt(0)),
  };
}
