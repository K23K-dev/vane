import { expect, it } from "vitest";
import { fields, pickerFields, pickerMetricsFor, type Operator } from "../features/screener/catalog";
import { comparisonOptions } from "../features/screener/comparisons";

const stocks = pickerMetricsFor("stock");
const etfs = pickerMetricsFor("etf");

function targets(catalog: typeof stocks, key: string, op: Operator = "gte") {
  return comparisonOptions(catalog, key, op).map(field => field.key);
}

it.each(["stock", "etf"] as const)("checks every %s period and line against the visible catalog", asset => {
  const catalog = pickerMetricsFor(asset);
  const visible = new Set(catalog);
  for (const {key, metric} of pickerFields.values()) {
    if (!visible.has(metric)) continue;
    const all = comparisonOptions(catalog, key, "eq");
    if (["text", "flag", "time", "date"].includes(metric.unit)) expect(all).toEqual([]);
    for (const other of all) {
      expect(other.key).not.toBe(key);
      expect(other.metric.unit).toBe(metric.unit);
      expect(visible.has(other.metric)).toBe(true);
      expect(targets(catalog, other.key, "eq")).toContain(key);
    }
    const daily = targets(catalog, key, "gt").filter(other => fields.has(key) && fields.has(other));
    expect(targets(catalog, key, "up")).toEqual(daily);
    expect(targets(catalog, key, "down")).toEqual(daily);
    expect(targets(catalog, key, "between")).toEqual([]);
    expect(targets(catalog, key, "show")).toEqual([]);
  }
});

it.each(["stock", "etf"] as const)("pairs related %s technical lines and lookbacks", asset => {
  const catalog = pickerMetricsFor(asset);
  expect(targets(catalog, "S027.126")).toEqual(["S027", "S027.63"]);
  expect(targets(catalog, "S046")).toEqual(["S026", "S026.20", "S026.50", "S026.90"]);
  expect(targets(catalog, "S078")).toEqual(["S078.minus"]);
  expect(targets(catalog, "S086")).toEqual(["S086.signal"]);
  expect(targets(catalog, "S086.histogram")).toEqual([]);
  expect(targets(catalog, "S098")).toEqual(["S098.d"]);
  expect(targets(catalog, "S096")).toEqual(["S909"]);
  expect(targets(catalog, "S096", "up")).toEqual([]);
  expect(targets(catalog, "S097.200", "up")).toContain("S080.50");
  expect(targets(catalog, "S038", "down")).toContain("S097.200");
});

it("offers session and current Donchian extremes only for equality with price", () => {
  for (const extreme of ["S031", "S033", "S079.upper", "S079.lower"]) {
    expect(targets(stocks, "S038", "eq")).toContain(extreme);
    for (const op of ["lt", "gt", "lte", "gte", "up", "down"] as const) {
      expect(targets(stocks, "S038", op)).not.toContain(extreme);
    }
  }
});

it("keeps valuation, earnings and growth comparisons on appropriate bases", () => {
  expect(targets(stocks, "S162")).toEqual(["S150", "S153"]); // Market cap vs equity or EV
  expect(targets(stocks, "S168")).toEqual(["S169"]); // Trailing vs forward P/E
  expect(targets(stocks, "S038")).toContain("S022"); // Analyst target
  expect(targets(stocks, "S038")).not.toContain("S108"); // EPS
  expect(targets(stocks, "S182")).toContain("S181"); // Fiscal year net income growth
  expect(targets(stocks, "S182")).not.toContain("S177"); // Quarterly EPS growth
  expect(targets(stocks, "E113")).toEqual([]);
});

it("keeps ETF expenses and cumulative weights separate from returns and allocations", () => {
  expect(targets(etfs, "E109")).toEqual([]);
  expect(targets(etfs, "E115")).toEqual([]);
  expect(targets(etfs, "E903")).toEqual(["E904", "E905"]);
  expect(targets(etfs, "E112")).toEqual(["E910", "E911"]);
  expect(targets(etfs, "E113")).toEqual(["S038"]);
  expect(targets(etfs, "S038")).not.toContain("S022");
});
