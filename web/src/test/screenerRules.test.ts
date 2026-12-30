import { expect, it } from "vitest";
import {
  catalog, fields, formatValue, matchesRule, metricValue, ruleLabel, type Rule,
} from "../features/screener/catalog";
import {
  clearFilters, columnLabel, measure, screenResults, screenStocks, visibleColumns, type Snapshot, type StockRow,
} from "../features/screener/screen";

const stock = {symbol: "ABC", name: "Example", sector: "Energy", price: 100, pe: null, eps_growth: null};
const sort = {by: "symbol", ascending: true};

function row(symbol: string, metrics?: StockRow["metrics"]): StockRow {
  return {...stock, symbol, metrics, history: [], dailyReturns: [], growth: null, change: null, sharpe: null, drawdown: null};
}

it("maps 58 distinct families to the 43 market fields and 100 technical fields", () => {
  expect(new Set(catalog.map(m => m.id)).size).toBe(58);
  for (const [group, families, outputs] of [["Market data", 21, 43], ["Technicals", 37, 100]] as const) {
    const metrics = catalog.filter(m => m.group === group);
    expect(metrics).toHaveLength(families);
    expect([...fields.values()].filter(f => f.metric.group === group)).toHaveLength(outputs);
    for (const metric of metrics) {
      expect(fields.get(metric.id)?.metric).toBe(metric);
      for (const [suffix, variant] of Object.entries(metric.variants)) {
        const key = metric.id + suffix;
        expect(fields.get(key)).toMatchObject({key, metric, variant});
        expect(columnLabel(key, "stock")).toBe(columnLabel(key, "etf"));
      }
    }
  }
  expect(fields.get("S037.ytd")?.variant).toBe("YTD");
  expect(fields.get("S080.200")?.variant).toBe("200D");
  expect(fields.get("S090.s5")?.variant).toBe("S5");
  expect(fields.get("S086.histogram")?.variant).toBe("Histogram");
});

it("keeps both menu presets, rule columns and references unique", () => {
  const rules: Rule[] = [
    {key: "S038", op: "gt", reference: "S080.50", value: 0},
    {key: "S080.50", op: "gt", reference: "S097.200", value: 0},
    {key: "S096", op: "gte", value: 30}, {key: "S096", op: "lte", value: 70},
  ];
  for (const asset of ["stock", "etf"] as const) {
    expect(columnLabel("symbol", asset)).toBe("Symbol");
    const overview = visibleColumns(asset, "Overview", rules);
    for (const key of ["pe", "growth"]) expect(overview.includes(key)).toBe(asset === "stock");
    const technicals = visibleColumns(asset, "Technicals", rules);
    expect(technicals).toContain("S100");
    const market = visibleColumns(asset, "Market data", rules);
    expect(market).toContain("S041");
    const performance = visibleColumns(asset, "Performance", rules);
    expect(performance).toEqual(expect.arrayContaining(["change", "sharpe", "drawdown"]));
    expect(overview).toContain("S041");
    expect(overview).not.toContain("change");
    for (const columns of [overview, market, technicals, performance]) {
      expect(columns).toEqual([...new Set(columns)]);
      expect(columns).toEqual(expect.arrayContaining(["symbol", "price", "S080.50", "S097.200", "S096"]));
      expect(columns).not.toContain("S038");
    }
  }
});

it("keeps Exchange and Analyst mean optional in stock Overview", () => {
  const optional = ["S005", "S001"];
  const rules = optional.map((key): Rule => ({key, op: "show", value: 0}));
  for (const directory of [true, false]) {
    const defaults = visibleColumns("stock", "Overview", [], "", directory);
    for (const key of optional) expect(defaults).not.toContain(key);
    expect(visibleColumns("stock", "Overview", rules, "", directory)).toEqual(expect.arrayContaining(optional));
  }
});

it("displays dates and sources alongside reviewed or derived observations", () => {
  const show = (key: string): Rule => ({key, op:"show", value:0});
  const stock = visibleColumns("stock", "Overview", ["S014", "S019", "S170"].map(show));
  expect(stock).toEqual(expect.arrayContaining(["S921", "S923", "S924"]));
  expect(stock).not.toContain("S014");
  expect(stock).not.toContain("S920");
  expect(formatValue("S014", 21458)).toBe("21,458");
  const terms = visibleColumns("bond", "Holdings", ["B109", "B095"].map(show), "LQD");
  expect(terms).toEqual(expect.arrayContaining(["B936", "B937"]));
  expect(terms).not.toContain("B934");
  expect(terms).not.toContain("B935");
  expect(visibleColumns("bond", "Terms", [show("B002")])).toContain("B913");
});

it("uses the row price and compares independent variants at the displayed precision", () => {
  const sample = row("ABC", {S038: 999, S080: 101, "S080.50": 100.004, "S080.200": 99.994});
  const test: Rule = {key: "S038", op: "gt", reference: "S080.50", value: 0};
  expect(metricValue(sample, "S038")).toBe(100);
  expect(matchesRule(sample, test)).toBe(false);
  expect(matchesRule(sample, {...test, op: "gte"})).toBe(true);
  expect(matchesRule(sample, {...test, key: "S080"})).toBe(true);
  expect(matchesRule(sample, {...test, key: "S080.50", reference: "S080.200"})).toBe(true);
  expect(matchesRule(sample, {...test, reference: "S097.200"})).toBe(false);
  expect(ruleLabel(test)).toBe("Price > EMA 50D");
});

it("combines inclusive ranges, negative limits and false breakout flags", () => {
  const rows = [
    row("A", {S041: -2, "S034.20": 0}), row("B", {S041: 1, "S034.20": 0}),
    row("C", {S041: -2.01, "S034.20": 0}), row("D", {S041: 0, "S034.20": 1}),
    row("E", {S041: 1.01, "S034.20": 0}), row("F", {S041: 0, "S034.20": null}),
  ];
  const rules: Rule[] = [
    {key: "S041", op: "between", value: -2, upper: 1},
    {key: "S034.20", op: "eq", value: 0},
  ];
  expect(screenStocks(rows, clearFilters, sort, rules)).toEqual(rows.slice(0, 2));
  expect(ruleLabel(rules[0])).toContain("-2%–1%");
  expect(ruleLabel(rules[1])).toContain("= No");
});

it("counts each eligible unknown once, excluding failed rules and unrelated search results", () => {
  const stocks = [
    row("SYM1", {S041: 2}), row("SYM2", {S041: -1}), row("OTHER", {S041: 1}),
    row("SYM3", {S041: 2, S096: 50, S102: 100}), row("SYM4", {S041: 2}),
  ];
  const rules: Rule[] = [{key: "S096", op: "gte", value: 40}, {key: "S102", op: "gt", value: 1},
    {key: "S041", op: "gt", value: 0}, {key: "S046", op: "show", value: 0}];
  const eligible = new Set(["SYM1", "SYM2", "SYM3", "OTHER"]);
  for (const order of [rules, [...rules].reverse()]) {
    expect(screenResults(stocks, {...clearFilters, search: "sym"}, sort, order, eligible))
      .toEqual({rows: [stocks[3]], missing: 1, incomplete: false});
  }
});

it("shows a column without requiring a value and rejects missing or nonfinite comparisons", () => {
  const show: Rule = {key: "S096", op: "show", value: 0};
  for (const sample of [row("A"), row("B", {}), row("C", {S096: null}), row("D", {S096: NaN}), row("E", {S096: Infinity})]) {
    expect(metricValue(sample, show.key)).toBeNull();
    expect(matchesRule(sample, show)).toBe(true);
    expect(matchesRule(sample, {...show, op: "lte", value: 100})).toBe(false);
  }
  expect(formatValue("S096", null)).toBe("—");
});

it("matches formatted thresholds and preserves per-unit precision", () => {
  const sample = row("ABC", {S100: -0.1234, S076: 0.9977, S096: 30.004});
  expect(formatValue("S100", -0.1234)).toBe("-0.123");
  expect(formatValue("S076", 0.9977)).toBe("0.998");
  expect(formatValue("S096", 30.004)).toBe("30.00");
  expect(formatValue("S046", 42000)).toBe("42,000");
  expect(formatValue("S043", 1.5)).toBe("1.50×");
  expect(formatValue("S038", 101)).toBe("$101.00");
  expect(formatValue("S027", -0.0001)).toBe("0.00");
  expect(formatValue("S029", -12.04)).toBe("-$12.04");
  expect(matchesRule(sample, {key: "S100", op: "eq", value: -0.123})).toBe(true);
  expect(matchesRule(sample, {key: "S076", op: "lt", value: 0.998})).toBe(false);
  expect(matchesRule(sample, {key: "S096", op: "lte", value: 30})).toBe(true);
});

it("uses the displayed price as an equality threshold even at a half cent", () => {
  const sample = {price: 1.005};
  const displayed = Number(formatValue("S038", sample.price).slice(1));
  expect(matchesRule(sample, {key: "S038", op: "eq", value: displayed})).toBe(true);
});

it("sorts variants by raw values with symbol tie breaks and missing values last either way", () => {
  const rows = [row("A", {"S027.63": null}), row("D", {"S027.63": 1.001}),
    row("B", {"S027.63": 1.002}), row("C", {"S027.63": 1.001})];
  const symbols = (ascending: boolean) =>
    screenStocks(rows, clearFilters, {by: "S027.63", ascending}).map(r => r.symbol);
  expect(symbols(true)).toEqual(["C", "D", "B", "A"]);
  expect(symbols(false)).toEqual(["B", "C", "D", "A"]);
});

it("preserves daily filters on short histories without inventing longer returns or risk values", () => {
  const dates = Array.from({length: 64}, (_, i) => new Date(Date.UTC(2026, 0, i + 1)).toISOString().slice(0, 10));
  const history = [...Array(21).fill(100), 110];
  const snapshot: Snapshot = {
    asset: "etf", dates, stale: false, as_of: dates.at(-1)!, universe_size: 1,
    rows: [{...stock, history, metrics: {S043: 1.5}}],
  };
  const rates = dates.map(date => ({date, value: 3}));
  const [short] = measure(snapshot, 3, rates);
  expect(short).toMatchObject({history, dailyReturns: [], change: null, drawdown: null, sharpe: null});
  const rules: Rule[] = [{key: "S043", op: "gte", value: 1.5}];
  expect(screenStocks([short], clearFilters, sort, rules)).toEqual([short]);
  for (const key of ["change", "drawdown", "sharpe"]) {
    expect(screenStocks([short], {...clearFilters, [key]: "0"}, sort, rules)).toEqual([]);
  }
  const [full] = measure(snapshot, 1, rates);
  expect(full.change).toBeCloseTo(10);
  expect(full.drawdown).toBe(0);
  expect(full.sharpe).not.toBeNull();
});
