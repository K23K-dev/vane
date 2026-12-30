import { fields as daily, pickerFields, type Field, type Metric, type Operator } from "./catalog.ts";

// A shared display unit does not make two measurements comparable. Opt in by
// field key so lines of a single indicator can have different counterparts.
const peers = new Map<string, Set<string>>();
const touches = new Map<string, Set<string>>();

function pair(left: string[], right = left, table = peers) {
  for (const a of left) {
    for (const b of right) {
      if (a === b) continue;
      if (!table.has(a)) table.set(a, new Set());
      if (!table.has(b)) table.set(b, new Set());
      table.get(a)!.add(b);
      table.get(b)!.add(a);
    }
  }
}

function variants(id: string) {
  return [...pickerFields.values()].filter(f => f.metric.id === id).map(f => f.key);
}

// Compare the same measure over different windows, or with its current observation.
pair(variants("S027")); // Beta
pair(variants("S037")); // Performance
pair(variants("S045")); // Volatility
pair(["S046", ...variants("S026")]); // Volume and average volume
pair(["S040", ...variants("S039")]); // Dollar turnover
pair(["S044", ...variants("S043")]); // Relative volume
pair(["S068", "S071"]); // Daily range and true range as percentages

// Only pair corresponding lines. MACD's histogram is already the difference.
pair(["S066", "S066.down"]); // Aroon
pair(["S078", "S078.minus"]); // Directional movement
pair(["S086", "S086.signal"]);
pair(["S098", "S098.d"]); // Stochastic
pair(["S099", "S099.d"]); // Stochastic RSI
pair(["S096", "S909"]); // Daily and intraday RSI

const prices = ["S038", "S036", "S031", "S033"]; // Close, open, high, low
const averages = [...variants("S097"), ...variants("S080"), "S081", "S103"];
pair(averages);
pair(prices, averages);
pair(["S038", "S036", "S102"]); // Close, open and session VWAP
pair(prices, [...variants("S073"), ...variants("S083"), "S079", "S089", ...variants("S091")]);
pair(["S073.upper", "S083.upper"]); // Bollinger vs Keltner squeeze
pair(["S073.lower", "S083.lower"]);
pair(prices, ["S082", "S082.base", "S082.a", "S082.b"]); // Today's Ichimoku lines
pair(["S082", "S082.base"]);
pair(["S082.a", "S082.b"]);
pair(["S082.leadingA", "S082.leadingB"]);

// The session range and Donchian extremes include today's prices. They
// can be touched, but a strict breakout against these same bars is impossible.
pair(["S038", "S036"], ["S031", "S033", "S079.upper", "S079.lower"], touches);
pair(["S031"], ["S079.upper"], touches);
pair(["S033"], ["S079.lower"], touches);

// Stock valuation levels, earnings, cash generation and distributions.
pair(["S038"], ["S022", "S188", "S193", "S213", "S217", "S245", "S252"]);
pair(["S022", "S213"]); // Analyst target and Graham's number
pair(["S108"], ["S105", "S109", "S212", "S222", "S257"]); // Trailing EPS
pair(["S257"], ["S212", "S222"]); // Dividends vs cash flow per share
pair(["S124", "S126"]); // Forecast and trailing revenue
pair(["S116", "S118"]); // Net income and continuing operations
pair(["S119", "S120"]); // Bank revenue before and after provisions
pair(["S133", "S135"], ["S116", "S261"]); // Operating/free cash flow vs income or dividends
pair(["S127", "S133"]); // CapEx vs operating cash flow
pair(["S162"], ["S153", "S150"]); // Market cap vs enterprise or book value
pair(["S160", "S161"]); // Trailing vs forward EV/revenue
pair(["S168", "S169"]); // Trailing vs forward P/E
pair(["S174", "S175"]); // Trailing vs forward P/S

// Balance sheet coverage, growth over matching periods and profitability.
pair(["S137", "S138"], ["S143", "S147", "S148"]); // Liquid assets vs obligations
pair(["S141", "S143"]); // Long- and short-term debt
pair(["S146"], ["S147", "S151"]); // Current assets vs liabilities
pair(["S150"], ["S140", "S148", "S151"]); // Equity vs goodwill, debt or liabilities
pair(["S176", "S178", "S179", "S180", "S181", "S182"]); // Fiscal-year growth
pair(["S258"], ["S179", "S181"]); // Dividend growth vs FCF or income growth
pair(["S183", "S184"]); // Year-over-year asset and debt growth
pair(["S197", "S208"]); // Debt and equity as fractions of assets
pair(["S229", "S241"]); // R&D and SG&A as fractions of sales
pair(["S210"], ["S203", "S220", "S224"]); // Cash flow vs earnings margins
pair(["S232", "S233"]); // Common vs parent equity returns
pair(["S231", "S235", "S238"]); // Returns on capital
pair(["S259"], ["S260", "S190", "S152"]); // Trailing dividend yield

// ETF-specific comparisons. Top-N weights are cumulative, not alternatives.
pair(["E113", "S038"]); // Reported NAV and price
pair(["E903", "E904", "E905"]); // Stock, bond and cash weights
pair(["E108", "E111"]); // 21-session fund asset and NAV changes
pair(["E112", "E910", "E911"]); // NAV total returns
pair(["E120", "E909"]); // Annualized and trailing yields
pair(["E121", "E908"]); // Annualized and trailing distributions per share

export function comparisonOptions(catalog: Metric[], key: string, op: Operator): Field[] {
  const current = pickerFields.get(key);
  if (!current || !catalog.includes(current.metric) || op === "show" || op === "between"
      || ["text", "flag", "time", "date"].includes(current.metric.unit)) return [];
  const cross = op === "up" || op === "down";
  if (cross && !daily.has(key)) return [];
  const allowed = peers.get(key);
  const equal = op === "eq" ? touches.get(key) : undefined;
  const available = new Set(catalog);
  return [...pickerFields.values()].filter(f => f.key !== key && f.metric.unit === current.metric.unit
    && available.has(f.metric) && (!cross || daily.has(f.key))
    && (current.metric.asset === "bond" || allowed?.has(f.key) || equal?.has(f.key)));
}
