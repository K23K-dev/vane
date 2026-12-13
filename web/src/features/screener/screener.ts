type Metric = number | null;
type Annual = { year: number; end: string; revenue: Metric; net_income: Metric; fcf: Metric; fcf_per_share?: Metric };
type Check = { label: string; value: string; passed: boolean | null };
export type Durability = {
  years: number; compounder: boolean; on_sale: boolean; recent: boolean;
  checks: Check[]; sale_checks: Check[]; risks: string[];
  revenue_years: Metric; positive_years: Metric; fcf_cagr: Metric; median_roic: Metric;
  pe_rank: Metric; yield_rank: Metric; median_pe: Metric; median_yield: Metric;
  observations: number; quarter_end: string | null; annual: Annual[];
};
export type ScorePart = {
  label: string; value: Metric; unit: "pct" | "x" | "years" | "pp"; points: Metric; weight: number;
};
export type Stock = {
  durability?: Durability;
  symbol: string; exchange?: string | null; name: string; sector: string; industry: string; sp500: boolean; nasdaq100: boolean;
  as_of: string; earnings: string | null; options: boolean | null;
  price: number; market_cap: Metric; pe: Metric; peer_group: string | null; peer_pe: Metric;
  pe_count: number; pe_rank: Metric; high_52w: Metric; avg_200d: Metric; drawdown: Metric;
  roe: Metric; growth: Metric; margin: Metric; debt_equity: Metric; fcf_yield: Metric;
  profitable_years: Metric; annual: Annual[]; warnings: string[];
  quality: Metric; valuation: Metric; quality_parts: ScorePart[]; value_parts: ScorePart[];
  roic: Metric; net_leverage: Metric; vs_200d: Metric; normal_yield: Metric;
  ev_ebitda: Metric; peer_ev_ebitda: Metric; ev_group: string | null; historical_ev_ebitda: Metric;
  fair_price: Metric; safety_margin: Metric;
};
export type Scan = {
  stocks: Stock[]; as_of: string | null; total: number; completed: number;
  refreshing: boolean; warning: string | null;
};

export const percent = (n: Metric, places = 1) => n == null ? "—" : n.toFixed(places) + "%";
export const multiple = (n: Metric) => n == null ? "—" : n.toFixed(1) + "×";
export const presets = {
  compounders: "Compounders", sale: "On Sale", value: "Deep Value", custom: "Custom", watchlist: "Watchlist",
};
export type Preset = keyof typeof presets;
export type SortKey = "symbol" | "sector" | "price" | "quality" | "valuation" | "roic" | "ev_ebitda" | "drawdown"
  | "fcf_yield" | "market_cap" | "median_roic" | "fcf_cagr" | "pe" | "pe_rank" | "yield_rank" | "status";
type Sort = { key: SortKey; asc: boolean };
export type ScreenState = {
  preset: Preset; index: string; sector: string; search: string; filters: Filters; sort: Sort; page: number;
};

export type Filters = {
  minCap: string; maxPrice: string; maxPE: string; maxRank: string; minDip: string; minYield: string;
  minQuality: string; minROE: string; minGrowth: string; minMargin: string; maxDebt: string;
  minValue: string; minRoic: string; maxLeverage: string; minSafety: string; maxEV: string;
  compounder: boolean; onSale: boolean; steady: boolean; positiveFCF: boolean; belowPeer: boolean;
  options: boolean; profitable: boolean; below200: boolean;
};
export const defaults = (id: Preset): Filters => ({
  minCap: id === "value" ? "10" : "", minQuality: id === "value" ? "75" : "",
  minRoic: id === "value" ? "10" : "", maxLeverage: id === "value" ? "2" : "",
  minValue: id === "value" ? "55" : "", minSafety: "", maxEV: "",
  maxPrice: "", maxPE: "", maxRank: "",
  minDip: "", minYield: "", minROE: "", minGrowth: "", minMargin: "", maxDebt: "",
  options: false, belowPeer: false, positiveFCF: id === "value",
  profitable: id === "value", below200: false, steady: false,
  compounder: id === "compounders", onSale: id === "sale",
});
const min = (v: Metric, limit: string) => limit === "" || (v != null && v >= Number(limit));
const max = (v: Metric, limit: string) => limit === "" || (v != null && v <= Number(limit));

export function matches(s: Stock, f: Filters) {
  return (!f.compounder || s.durability?.compounder === true) && (!f.onSale || s.durability?.on_sale === true)
    && min(s.market_cap == null ? null : s.market_cap / 1e9, f.minCap) && min(s.quality, f.minQuality)
    && min(s.valuation, f.minValue) && min(s.roic, f.minRoic) && max(s.net_leverage, f.maxLeverage)
    && min(s.safety_margin, f.minSafety) && max(s.ev_ebitda, f.maxEV)
    && (!f.steady || (s.durability?.recent === true && !s.durability.risks.length))
    && max(s.price, f.maxPrice) && max(s.pe, f.maxPE) && max(s.durability?.pe_rank ?? null, f.maxRank)
    && min(s.drawdown == null ? null : -s.drawdown, f.minDip) && min(s.fcf_yield, f.minYield)
    && min(s.roe, f.minROE) && min(s.growth, f.minGrowth) && min(s.margin, f.minMargin)
    && max(s.debt_equity, f.maxDebt) && (!f.options || s.options === true)
    && (!f.positiveFCF || (s.annual.at(-1)?.fcf ?? 0) > 0)
    && (!f.profitable || s.profitable_years === 4)
    && (!f.belowPeer || (s.pe != null && s.peer_pe != null && s.pe < s.peer_pe))
    && (!f.below200 || (s.avg_200d != null && s.price < s.avg_200d));
}

export function stockStatus(s: Stock) {
  const d = s.durability;
  if (d?.on_sale) return "On sale";
  if (d?.risks.length || s.warnings.length) return "Review";
  if (d?.compounder) return "Compounder";
  if (!d || d.checks.some(c => c.passed == null)) return "Unrated";
  return "Outside criteria";
}

function reading(s: Stock, key: SortKey) {
  switch (key) {
    case "status": return ["On sale", "Review", "Compounder", "Outside criteria", "Unrated"].indexOf(stockStatus(s));
    case "median_roic": case "fcf_cagr": case "pe_rank": case "yield_rank": return s.durability?.[key] ?? null;
    default: return s[key];
  }
}

export function sortStocks(rows: Stock[], {key, asc}: Sort) {
  return [...rows].sort((a, b) => {
    const x = reading(a, key), y = reading(b, key);
    if (x == null || y == null) return x === y ? a.symbol.localeCompare(b.symbol) : x == null ? 1 : -1;
    const order = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
    return (asc ? order : -order) || (b.quality ?? -1) - (a.quality ?? -1) || a.symbol.localeCompare(b.symbol);
  });
}
