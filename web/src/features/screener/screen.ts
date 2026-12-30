import { sharpeRatios, type Price } from "../backtest/simulate";
import { displayTicker } from "../../lib/ticker";
import { allFields as fields, fields as dailyFields, displayedNumber, matchesRule, metricValue, observable, pickerFields, type Rule, type Values } from "./catalog";

export type Asset = "stock" | "etf" | "bond";
export const batchSize = 50;

export type Stock = {
  symbol: string;
  listed_symbol?: string;
  logo?: string;
  exchange?: string;
  name: string;
  sector: string;
  price: number | null;
  pe: number | null;
  eps_growth: number | null;
  history: number[];
  metrics?: Values;
  previous?: Values;
  pattern?: string;
  retrieved?: string;
  cached?: boolean;
  unavailable?: string[];
};

export type Snapshot = {
  asset?: Asset;
  partial?: boolean;
  warnings?: string[];
  omitted?: string[];
  details?: boolean;
  scope?: string;
  source?: string;
  source_url?: string;
  as_of: string;
  dates: string[];
  universe_size: number;
  directory?: {
    exchanges: Record<string,number>; priced: number; as_of: string; intraday: boolean; bulk: string[];
    indexed?: boolean; source?: string; next_check?: string; version?: string;
  };
  stale: boolean;
  rows: Stock[];
};

export const periods = [1, 2, 3] as const;
export type Period = typeof periods[number];
export const columns = {
  symbol: "Symbol", price: "Price", change: "Return", sharpe: "Sharpe",
  drawdown: "Max drawdown", pe: "P/E", growth: "EPS YoY",
};
export type Column = string;
export type Sort = { by: Column; ascending: boolean };

const common = {
  Performance: ["change", "sharpe", "drawdown", "S041", "S045"],
  "Market data": ["S041", "S046", "S043", "S027", "S045"],
  Technicals: ["S096", "S080.50", "S097.200", "S086", "S100"],
};
export const presets: Record<Asset, Record<string, string[]>> = {
  stock: {
    Overview: ["S041", "S046", "S043", "S162", "pe", "S108", "growth", "S259", "S018"], ...common,
    Forecasts: ["S902", "S109", "S124", "S022", "S023", "S001"],
    Valuation: ["S162", "S168", "S169", "S164", "S174"],
    Financials: ["S900", "S126", "S116", "S135", "S182", "S220"],
    Quality: ["S214", "S224", "S233", "S196", "S199"],
    Dividends: ["S259", "S257", "S256", "S254", "S255"],
  },
  etf: {
    Overview: ["S041", "S046", "S043", "E107", "E109", "E112", "E909", "E003"], ...common,
    Fund: ["E002", "E003", "E107", "E109", "E113", "E115"],
    Distributions: ["E118", "E907", "E908", "E909", "E120", "E112"],
  },
  bond: {
    Terms: ["B009", "B015", "B082", "B069", "B900", "B901"],
    Auctions: ["B902", "B903", "B904", "B016", "B066"],
    Survey: ["B913", "B005", "B002", "B004", "B030", "B029"],
    Buybacks: ["B905", "B019", "B028", "B040", "B036"],
    Risk: ["B905", "B039", "B040", "B035", "B036", "B038", "B041"],
  },
};
export type View = string;
const holdings = {
  Holdings: ["B015", "B082", "B921", "B922", "B923", "B924"],
  "Call terms": ["B094", "B095", "B098", "B099", "B106", "B936"],
  Exposure: ["B060", "B927", "B928", "B929", "B930"],
  Risk: ["B015", "B907", "B925", "B924", "B922", "B923"],
};
const filingViews: Record<string, string[]> = {
  Holdings: ["B015", "B082", "B907", "B921", "B928", "B929"],
  Exposure: ["B927", "B013", "B930", "B929", "B928"],
};
export const bondFunds = ["LQD", "HYG"];
export function viewsFor(asset: Asset, scope = "", publishedFields?: ReadonlySet<string>): Record<string, string[]> {
  if (asset === "bond" && publishedFields) {
    const views: Record<string, string[]> = {};
    for (const [view, keys] of Object.entries(scope ? filingViews : presets.bond)) {
      if (view === "Survey") continue;
      const present = keys.filter(key => publishedFields.has(key));
      // A date alone does not make a usable buyback or auction view.
      if (view === "Terms" || view === "Holdings" || present.some(key => !["B902", "B905"].includes(key))) {
        views[view] = present;
      }
    }
    return views;
  }
  if (asset === "bond" && scope === "HYG") {
    return {Holdings: holdings.Holdings, Exposure: holdings.Exposure, Risk: holdings.Risk};
  }
  return asset === "bond" && bondFunds.includes(scope) ? holdings : presets[asset];
}
export function defaultSort(asset: Asset) {
  return asset === "bond" ? {by: "B015", ascending: true} : {by: asset === "stock" ? "S162" : "E107", ascending: false};
}
export function visibleColumns(asset: Asset, view: View, rules: Rule[], scope = "", directory = false,
                               publishedFields?: ReadonlySet<string>) {
  const extra = rules.flatMap(r => r.reference ? [r.key, r.reference] : [r.key]).filter(key => pickerFields.has(key));
  const marketOverview = asset === "stock"
    ? ["S041", "S046", "S043", "S162", "pe", "S108", "S259", "S018"]
    : ["S041", "S046", "S043", "E107", "E109", "E113", "E007"];
  const defaults = directory && view === "Overview" ? marketOverview : viewsFor(asset, scope, publishedFields)[view] ?? [];
  const preset = defaults.filter(k => pickerFields.has(k) || k in columns);
  if (asset === "bond") {
    const dates = [];
    if (extra.some(k => /^B(00[1-5]|029|030|033|034)$/.test(k))) dates.push("B913");
    if (extra.some(k => /^B(008|019|020|021|026|028|032|03[5-9]|04[01]|071|911)$/.test(k))) dates.push("B905");
    if (extra.some(k => ["B903","B904","B912"].includes(k))) dates.push("B902");
    if (extra.some(k => ["B069","B070"].includes(k))) dates.push("B900");
    if (scope && extra.some(k => /^B(08[68]|09[34589]|10[234689])$/.test(k))) dates.push("B936");
    if (extra.includes("B109")) dates.push("B937");
    return [...new Set(["symbol", ...dates, ...extra, ...preset])]
      .filter(key => key === "symbol" || !publishedFields || publishedFields.has(key));
  }
  if (extra.includes("S019")) extra.push("S921");
  if (extra.includes("S170") || extra.includes("S922")) extra.push("S923", "S924");
  return [...new Set(["symbol", "price", ...extra.filter(key => key !== "S038"),
    ...preset.filter(key => key !== "pe" || !extra.includes("S168"))])];
}

export function columnLabel(key: Column, asset: Asset) {

  if (key === "symbol" && asset === "bond") return "Bond";
  const labels: Record<string,string> = {S041:"Chg %", S046:"Vol", S162:"Mkt cap", S108:"EPS dil TTM", S259:"Div yield %", S001:"Analyst mean"};
  return labels[key] ?? fields.get(key)?.label ?? columns[key as keyof typeof columns];
}

type Sortable = Stock & Partial<Pick<StockRow, "change" | "drawdown" | "sharpe" | "growth">>;
export function exactTicker(row: Stock, query: string) {
  return [row.symbol, row.listed_symbol, displayTicker(row.symbol)].some(t => t?.toLowerCase() === query);
}

export function listingOrder(sort: Sort, query: string) {
  return (a: Sortable, b: Sortable) => {
    if (query) {
      // Short symbols such as F otherwise get buried under thousands of name matches.
      const priority = Number(exactTicker(b, query)) - Number(exactTicker(a, query));
      if (priority) return priority;
    }
    const left = sortValue(a, sort.by), right = sortValue(b, sort.by);
    // Missing observations stay last in either sort direction.
    if (left == null || right == null) return Number(left == null) - Number(right == null);
    if (left === right) return a.symbol.localeCompare(b.symbol);
    return (left < right ? -1 : 1) * (sort.ascending ? 1 : -1);
  };
}

export function sortValue(row: Sortable, key: Column) {
  return fields.has(key) ? metricValue(row, key) : row[key as keyof typeof columns];
}

export const clearFilters = {
  search: "", sector: "",
  price: "", change: "", sharpe: "", drawdown: "", pe: "", growth: "",
};
export type Filters = typeof clearFilters;
export type ScreenState = {
  filters: Filters; period: Period; sort: Sort; title?: string; rules: Rule[]; view: View;
};

// One more closing price than daily returns. Keep raw closing prices for display
// and use adjusted history throughout the performance calculations.
export function measure(snapshot: Snapshot, period: Period, rates: Price[], performance = true) {
  if (!performance) return snapshot.rows.map(stock => ({
    ...stock, dailyReturns: [] as number[], change: null, drawdown: null, sharpe: null,
    growth: stock.eps_growth == null ? null : 100 * stock.eps_growth,
  }));
  const count = period * 21 + 1;
  const dates = snapshot.dates.slice(-count);
  const series = snapshot.rows.map(stock => {
    const history = stock.history.slice(-count);
    const complete = history.length === count;
    let peak = history[0], drawdown = 0;
    const dailyReturns = (complete ? history.slice(1) : []).map((price, i) => {
      peak = Math.max(peak, price);
      drawdown = Math.min(drawdown, 100 * (price / peak - 1));
      return price / history[i] - 1;
    });
    return {
      ...stock, history, dailyReturns, drawdown: complete ? drawdown : null,
      change: complete ? 100 * (history.at(-1)! / history[0] - 1) : null,
      growth: stock.eps_growth == null ? null : 100 * stock.eps_growth,
    };
  });
  const ratios = snapshot.asset === "bond" ? series.map(() => null) : sharpeRatios({dates, series}, rates);
  return series.map((row, i) => ({ ...row, sharpe: ratios[i] }));
}

export type StockRow = ReturnType<typeof measure>[number];

// details.py reports failed sources separately. A failed company profile,
// for example, says nothing about whether the intraday bars were checked.
export function detailUnavailable(key: string, failures?: string[]) {
  if (!failures?.length || dailyFields.has(key) || key === "S075") return false;
  if (failures.includes("details")) return true;
  if (failures.includes("distributions") && ["E118", "E119", "E120", "E121", "E907", "E908", "E909"].includes(key)) return true;
  if (["S032", "S044", "S102", "S909"].includes(key)) {
    return failures.includes("intraday");
  }
  const id = Number(key.slice(1));
  return failures.includes("profile") || (failures.includes("statements") && key.startsWith("S") &&
    ((id >= 105 && id <= 261) || (id >= 900 && id <= 903)));
}

// Screen at the precision shown in the table. Sort by the underlying values.
function minimum(value: number | null, limit: string) {
  return !limit || (value != null && Number(value.toFixed(2)) >= Number(limit));
}

function maximum(value: number | null, limit: string, digits = 2) {
  return !limit || (value != null && Number(value.toFixed(digits)) <= Number(limit));
}

export function matchesQuote(row: Stock, filters: Filters) {
  return (!filters.price || (row.price != null && displayedNumber("S038", row.price) <= Number(filters.price)))
    && maximum(row.pe, filters.pe, 1);
}

export function screenResults(stocks: StockRow[], filters: Filters, sort: Sort, rules: Rule[], candidates?: ReadonlySet<string>) {
  const query = filters.search.trim().toLowerCase();
  let missing = 0, incomplete = false;
  const rows = stocks.filter(row => {
    const name = !query ? "" : [row.symbol, row.listed_symbol, displayTicker(row.symbol), row.name].join(" ").toLowerCase();
    if (!name.includes(query) || (filters.sector && filters.sector !== row.sector)
        || !matchesQuote(row, filters) || !minimum(row.change, filters.change)
        || !minimum(row.sharpe, filters.sharpe) || !maximum(row.drawdown == null ? null : -row.drawdown, filters.drawdown)
        || !minimum(row.growth, filters.growth)) return false;
    // A known failure rules the row out even if a different condition lacks data.
    let unknown = false, unchecked = false;
    for (const rule of rules) {
      if (rule.op === "show" || matchesRule(row, rule)) continue;
      if (observable(row, rule)) return false;
      unknown = true;
      if (row.unavailable?.length) {
        unchecked ||= [rule.key, rule.reference].some(key => key && metricValue(row, key) == null &&
          detailUnavailable(key, row.unavailable));
      }
    }
    if (unchecked) incomplete = true;
    else if (unknown && (!candidates || candidates.has(row.symbol))) missing++;
    return !unknown;
  }).sort(listingOrder(sort, query));
  return {rows, missing, incomplete};
}

export function screenStocks(stocks: StockRow[], filters: Filters, sort: Sort, rules: Rule[] = []) {
  return screenResults(stocks, filters, sort, rules).rows;
}
