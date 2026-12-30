// A family is one entry in docs/screener/filters.csv. The stock ID is shared by
// both menus. Variants are independently filterable API outputs, not new families.
import { extended } from "./extended.ts";
import { hostedScreener } from "./source.ts";
import type { Asset } from "./screen";
type Unit = "price" | "usd" | "shares" | "percent" | "number" | "ratio" | "flag" | "rating" | "text" | "date" | "time";
type Variants = Record<string, string>;
export type Metric = {
  id: string;
  name: string;
  short: string;
  unit: Unit;
  hint: string;
  variants: Variants;
  group: string;
  alias?: string;
  asset?: Asset | "both";
};

function metric(id: string, name: string, short: string, unit: Unit, hint: string, variants: Variants = {"": ""}): Metric {
  return {id, name, short, unit, hint, variants, group: id < "S066" ? "Market data" : "Technicals"};
}

function sessions(primary: number, ...alternates: number[]) {
  const options: Variants = {"": primary + "D"};
  for (const days of alternates) options["." + days] = days + "D";
  return options;
}
const volume = sessions(10, 20, 50, 90);
const extremes = sessions(252, 20, 50);
const averages = sessions(20, 10, 30, 50, 100, 200);
const bands = {"": "Middle", ".upper": "Upper", ".lower": "Lower"};
const stochastic = {"": "%K", ".d": "%D"};
function pivot(name: string, id: string, levels: number) {
  const variants: Variants = {"": "Pivot"};
  for (let i = 1; i <= levels; i++) {
    variants[".r" + i] = "R" + i;
    variants[".s" + i] = "S" + i;
  }
  return metric(id, "Pivot points " + name, name, "price",
    "Daily pivot, support (S) and resistance (R) from the prior session." +
    (name === "Woodie" ? " Includes the current open." : ""), variants);
}
const rating = "Scores range from −1 to +1. Neutral covers −0.10 to +0.10. Strong readings exceed ±0.50.";

export const catalog = [
  metric("S026", "Average volume", "Avg vol", "shares", "Mean daily share volume including the latest session.", volume),
  metric("S027", "Beta", "Beta", "number", "Sensitivity of adjusted daily returns to SPY. A 252-day beta needs 253 matching closes. Try 63 or 126 days for shorter histories.", sessions(252, 63, 126)),
  metric("S028", "Change from open %", "From open %", "percent", "Today's open to close as a percentage of the open."),
  metric("S029", "Change from open", "From open", "usd", "Close minus open, in dollars."),
  metric("S030", "Gap %", "Gap", "percent", "Today's open versus the prior close."),
  metric("S031", "High", "High", "price", "Highest price of the session."),
  metric("S033", "Low", "Low", "price", "Lowest price of the session."),
  metric("S034", "New high", "New high", "flag", "High strictly above all highs in the prior window. 252 sessions is about 52 weeks.", extremes),
  metric("S035", "New low", "New low", "flag", "Low strictly below all lows in the prior window. 252 sessions is about 52 weeks.", extremes),
  metric("S036", "Open", "Open", "price", "Opening price of the session."),
  metric("S037", "Performance %", "Perf", "percent", "Price change from the open that many calendar days ago. Rolls back to the prior session. YTD uses the first open of the year.",
    {"": "30d", ".7": "7d", ".90": "90d", ".180": "180d", ".365": "365d", ".ytd": "YTD"}),
  metric("S038", "Price", "Price", "price", "Latest completed close. Compare with a moving average or a band."),
  metric("S039", "Price × average volume", "Avg liquidity", "usd", "Closing price times average daily share volume.", volume),
  metric("S040", "Price × volume (turnover)", "Turnover", "usd", "Closing price times session volume in dollars."),
  metric("S041", "Price change %", "Change %", "percent", "Percent change since the previous close."),
  metric("S042", "Price change", "Change $", "usd", "Close minus previous close in dollars."),
  metric("S043", "Relative volume", "Rel vol", "ratio", "Volume divided by the mean of the preceding sessions. 2× means twice the usual volume.", volume),
  metric("S045", "Volatility", "Volatility", "percent", "Daily true range as a percent of low, or the average high–low range as a percent of low over 7 or 30 calendar days.",
    {"": "1D", ".7": "7d", ".30": "30d"}),
  metric("S046", "Volume", "Volume", "shares", "Shares traded in the session."),
  metric("S047", "Volume change %", "Vol Δ %", "percent", "Volume compared with the preceding session, in percent."),
  metric("S048", "Volume change", "Vol Δ", "shares", "Difference in shares traded since the preceding session."),

  metric("S066", "Aroon", "Aroon", "number", "Recency of highs and lows over 14 periods on a 0–100 scale.", {"": "Up", ".down": "Down"}),
  metric("S067", "Average daily range", "ADR 14", "usd", "Mean high minus low over 14 sessions."),
  metric("S068", "Average daily range %", "ADR % 14", "percent", "Average daily range over 14 sessions divided by price."),
  metric("S069", "Average directional index", "ADX 14", "number", "Directional trend strength over 14 sessions, from 0 to 100."),
  metric("S070", "Average true range", "ATR 14", "usd", "Wilder-smoothed 14-session range including gaps."),
  metric("S071", "Average true range %", "ATR % 14", "percent", "Average true range over 14 sessions relative to price."),
  metric("S072", "Awesome oscillator", "AO", "usd", "5-session minus 34-session average of bar midpoints."),
  metric("S073", "Bollinger Bands", "BB", "price", "20-session simple moving average with bands two standard deviations away.", bands),
  metric("S074", "Bull bear power", "BBP", "usd", "High and low relative to EMA 13. Combined adds both differences.", {"": "Combined", ".bull": "Bull", ".bear": "Bear"}),
  metric("S076", "Chaikin money flow", "CMF 20", "number", "20-session volume-weighted close location, from −1 to +1."),
  metric("S077", "Commodity channel index", "CCI 20", "number", "Typical price relative to its 20-session mean and mean deviation."),
  metric("S078", "Directional movement index", "DMI 14", "number", "Wilder-smoothed positive and negative directional movement over 14 sessions.", {"": "+DI", ".minus": "−DI"}),
  metric("S079", "Donchian channels", "Donchian", "price", "20-session high, low and midpoint including today's prices.", bands),
  metric("S080", "Exponential moving average", "EMA", "price", "Recent closes carry more weight. Compare price to the average, or compare two lengths.", averages),
  metric("S081", "Hull moving average", "HMA 9", "price", "9-session average using nested weighted moving averages."),
  metric("S082", "Ichimoku cloud", "Ichimoku", "price", "9, 26 and 52 sessions. Current spans use values from 26 bars ago. Leading spans project today's values forward.",
    {"": "Conversion", ".base": "Base", ".a": "Span A", ".b": "Span B", ".leadingA": "Leading A", ".leadingB": "Leading B"}),
  metric("S083", "Keltner channels", "Keltner", "price", "EMA 20 with bands two 10-session true ranges away.", bands),
  metric("S084", "Momentum", "MOM 10", "usd", "Price minus the close 10 sessions earlier."),
  metric("S085", "Money flow index", "MFI 14", "number", "Positive versus negative money flow over 14 sessions on a 0–100 scale."),
  metric("S086", "Moving average convergence divergence", "MACD", "usd", "EMA 12 minus EMA 26. Signal uses EMA 9 of MACD. Histogram is line minus signal.",
    {"": "Line", ".signal": "Signal", ".histogram": "Histogram"}),
  metric("S087", "Moving averages rating", "MA rating", "rating", "Mean of 15 trend votes. " + rating),
  metric("S088", "Oscillators rating", "Osc rating", "rating", "Mean of 11 oscillator votes. " + rating),
  metric("S089", "Parabolic SAR", "SAR", "price", "Trailing reversal level with an acceleration step of 0.02 and a cap of 0.20."),
  pivot("Camarilla", "S090", 5), pivot("Classic", "S091", 4), pivot("DeMark", "S092", 1),
  pivot("Fibonacci", "S093", 3), pivot("Woodie", "S094", 4),
  metric("S095", "Rate of change", "ROC 10", "percent", "Price change over 10 trading sessions."),
  metric("S096", "Relative strength index", "RSI 14", "number", "14-session Wilder RSI from 0 to 100. Common thresholds are 30 and 70."),
  metric("S097", "Simple moving average", "SMA", "price", "Arithmetic mean of daily closes over the selected sessions.", averages),
  metric("S098", "Stochastic", "Stoch", "number", "Close within its 14-session range, smoothed over 3 and 3 sessions.", stochastic),
  metric("S099", "Stochastic RSI", "Stoch RSI", "number", "RSI 14 within its 14-session range, smoothed over 3 and 3 sessions.", stochastic),
  metric("S100", "Technical rating", "Tech rating", "rating", "Equally weighted trend and oscillator ratings. " + rating),
  metric("S101", "Ultimate oscillator", "UO", "number", "Buying pressure relative to true range over 7, 14 and 28 sessions."),
  metric("S103", "Volume-weighted moving average", "VWMA 20", "price", "Mean of 20 closes weighted by their trading volumes."),
  metric("S104", "Williams percent range", "Williams %R", "number", "Distance from the 14-session high, scaled from −100 to 0."),
];

export type Field = {key: string; label: string; metric: Metric; variant: string};
export const fields = new Map<string, Field>();
for (const metric of catalog) {
  for (const [suffix, variant] of Object.entries(metric.variants)) {
    const key = metric.id + suffix;
    fields.set(key, {key, metric, variant, label: [metric.short, variant].filter(Boolean).join(" ")});
  }
}

export const allFields = new Map(fields);
type Definition = readonly [Asset | "both", string, string, string, Unit, string, string];
// Corporate terms and valuations refer to the reporting date on the hosted screener.
const publishedBondFields: Record<string, [string, string]> = {
  B907: ["Years left", "Days from the snapshot date to contractual maturity divided by 365.25."],
  B920: ["Holdings date", "Reporting date of the fund’s SEC Form N-PORT holdings."],
  B921: ["Value / $100", "Reported position value divided by principal held, per $100 of par on the filing’s reporting date."],
  B927: ["Issuer country", "Issuer country code reported on SEC Form N-PORT."],
  B931: ["Source fund", "Ticker of the fund reporting the position."],
  B932: ["Holding name", "Holding name in the fund’s SEC Form N-PORT filing."],
};
const additional = Object.entries<Definition>(extended).map(([id, [asset, group, name, short, unit, hint, alias]]) => {
  const entry: Metric = {asset, group, id, name, short, unit, hint, alias, variants: {"": ""}};
  if (hostedScreener() && publishedBondFields[id]) {
    [entry.name, entry.hint] = publishedBondFields[id];
    entry.short = entry.name;
  }
  allFields.set(id, {key: id, label: entry.short, metric: entry, variant: ""});
  return entry;
});
const commonTerms = new Set(["B011", "B013", "B015", "B082", "B086", "B093", "B104", "B907"]);
export function metricsFor(asset: Asset, scope?: string) {
  const extras = additional.filter(m => {
    if (asset !== "bond") return m.asset === asset || m.asset === "both";
    if (m.asset !== "bond") return false;
    if (scope === undefined || commonTerms.has(m.id) || m.group === "Imported data") return true;
    return Boolean(scope) === (m.group === "Ratings" || m.group === "Prospectus terms"
      || m.id === "B060" || Number(m.id.slice(1)) >= 920);
  });
  return [...(asset === "bond" ? [] : catalog), ...extras.filter(m => m.group !== "Imported data"),
    ...extras.filter(m => m.group === "Imported data")];
}

// Keep the full registry for coverage checks and legacy templates. All interactive
// paths share this selection, including both aliases of each stock/ETF measure.
const retiredMetrics = new Set([
  // Stock and ETF market data and technicals share stock IDs, including every variant.
  "S029", "S032", "S042", "S048", "S067", // Absolute changes, last print and dollar range
  "S072", "S074", "S084", "S087", "S088", "S101", "S104", // Oscillators and component ratings
  "S090", "S092", "S093", "S094", // Keep Classic pivots
  // Stock identifiers, IPO terms and shareholder counts
  "S002", "S004", "S011", "S012", "S013", "S014", "S015", "S016", "S020", "S021", "S920",
  "S204", "S211", "S223", "S228", "S247", "S248", // Keep revenue and net income per employee
  "S246", "S253", // Tobin's Q and Zmijewski score
  "E004", "E006", "E015", // ETF classification, registration and currency
  "E013", "E014", "E098", // US venue flag, strategy and USD currency hedge
  "B059", "B089", "B090", // Guarantor, guarantee flag and guarantee type
]);
export function isSelectableMetric(metric: Metric) {
  return !retiredMetrics.has(metric.id) && metric.group !== "Modeled scenarios"
    && metric.group !== "Ratings" && metric.group !== "Imported data";
}
export const pickerFields = new Map([...allFields].filter(([, field]) => isSelectableMetric(field.metric)));
export function pickerMetricsFor(asset: Asset, scope?: string) {
  return metricsFor(asset, scope).filter(isSelectableMetric);
}

export const operators = {
  gte: "At least", lte: "At most", gt: "Above", lt: "Below", between: "Between", eq: "Equals", show: "Show column",
  up: "Crossed above", down: "Crossed below",
};
export type Operator = keyof typeof operators;
export type Rule = {key: string; op: Operator; value: number; upper?: number; reference?: string; choices?: string[]};
const signs = {gte: "≥", lte: "≤", gt: ">", lt: "<", between: "–", eq: "=", show: "", up: "↗", down: "↘"};

export type Values = Record<string, number | string | null>;
type Observation = {metrics?: Values; price: number | null; previous?: Values; pe?: number | null};
export function metricValue(row: Observation, key: string) {
  const value = key === "S038" ? row.price : key === "S168" ? row.pe ?? row.metrics?.S168 : row.metrics?.[key];
  if (typeof value === "string" && value.trim()) {
    if (allFields.get(key)?.metric.unit === "date") {
      const ms = Date.parse(value);
      return Number.isFinite(ms) ? Math.floor(ms / 86400000) : null;
    }
    if (allFields.get(key)?.metric.unit === "text") return value;
  }
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function precision(key: string, value?: number | null) {
  if (key === "S014" || key === "S014.csv") return 0;
  const unit = allFields.get(key)!.metric.unit;
  if (unit === "flag" || unit === "date" || unit === "time") return 0;
  if (key === "B928") return 5;
  if (key.startsWith("B")) return unit === "price" ? 4 : unit === "usd" && key !== "B036" ? 2 : 3;
  if (unit === "price" && value != null && Math.abs(value) < 1) return 4;
  if (unit === "rating" || key === "S076") return 3;
  return 2;
}

export function displayedNumber(key: string, value: number) {
  return Number(value.toFixed(precision(key, value))) || 0;
}

export function formatValue(key: string, value: number | string | null, threshold = false) {
  if (value == null) return "—";
  if (typeof value === "string") return value;
  const unit = allFields.get(key)!.metric.unit;
  if (unit === "date" || unit === "time") {
    const date = new Date(value * (unit === "date" ? 86400000 : 1000));
    if (!Number.isFinite(date.getTime())) return "—";
    return unit === "date" ? date.toISOString().slice(0, 10) : date.toISOString().slice(11, 19);
  }
  if (unit === "flag") return value ? "Yes" : "No";
  const digits = precision(key, value);
  const rounded = displayedNumber(key, value);
  const dollars = unit === "usd" || unit === "price";
  const n = rounded.toLocaleString("en-US", {
    ...(dollars ? {style: "currency", currency: "USD"} : {}),
    minimumFractionDigits: threshold || unit === "shares" ? 0 : digits, maximumFractionDigits: digits,
  });
  return n + (unit === "percent" ? "%" : unit === "ratio" ? "×" : "");
}

export function ruleLabel(rule: Rule) {
  const label = allFields.get(rule.key)!.label;
  if (rule.op === "show") return label;
  if (rule.choices) return label + " · " + rule.choices.join(" or ");
  const a = rule.reference ? allFields.get(rule.reference)!.label : formatValue(rule.key, rule.value, true);
  return label + " " + (rule.op === "between"
    ? a + "–" + formatValue(rule.key, rule.upper!, true)
    : signs[rule.op] + " " + a);
}

export function observable(row: Observation, rule: Rule) {
  if (metricValue(row, rule.key) == null || (rule.reference && metricValue(row, rule.reference) == null)) return false;
  return !["up", "down"].includes(rule.op) || (typeof row.previous?.[rule.key] === "number" &&
    (!rule.reference || typeof row.previous?.[rule.reference] === "number"));
}

export function matchesRule(row: Observation, rule: Rule) {
  if (rule.op === "show") return true;
  const raw = metricValue(row, rule.key);
  if (raw == null) return false;
  if (typeof raw === "string") return rule.choices?.includes(raw) === true;
  const value = displayedNumber(rule.key, raw);
  const threshold = rule.reference ? metricValue(row, rule.reference) : rule.value;
  if (typeof threshold !== "number") return false;
  const limit = rule.reference ? displayedNumber(rule.reference, threshold) : threshold;
  switch (rule.op) {
    case "gte": return value >= limit;
    case "lte": return value <= limit;
    case "gt": return value > limit;
    case "lt": return value < limit;
    case "eq": return value === limit;
    case "between": return value >= limit && value <= rule.upper!;
    case "up":
    case "down": {
      const prev = row.previous?.[rule.key];
      const ref = rule.reference ? row.previous?.[rule.reference] : rule.value;
      if (typeof prev !== "number" || typeof ref !== "number") return false;
      const before = displayedNumber(rule.key, prev);
      const boundary = rule.reference ? displayedNumber(rule.reference, ref) : ref;
      return rule.op === "up" ? before <= boundary && value > limit : before >= boundary && value < limit;
    }
  }
}
