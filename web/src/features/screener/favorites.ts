import { clearFilters, defaultSort, type Asset, type ScreenState } from "./screen";
import type { Rule } from "./catalog";

export function favorites(asset: Asset, scope: string, publishedFields?: ReadonlySet<string>) {
  const results: Record<string, ScreenState> = {};
  function add(title: string, by: string, rules: Rule[] = [], ascending = false, view = "Overview") {
    if (publishedFields && title !== "All bonds" &&
        (!publishedFields.has(by) || rules.some(rule => !publishedFields.has(rule.key)))) return;
    results[title] = {title, rules, period: 3, view, filters: clearFilters, sort: {by, ascending}};
  }
  const positive = (key: string, value = 0): Rule => ({key, op: "gt", value});
  const below = (key: string, value: number): Rule => ({key, op: "lt", value});
  const {by, ascending} = defaultSort(asset);
  if (asset === "stock") {
    add("All stocks", by);
    add("Most capitalized", by, [positive(by, 100e9)]);
    add("Highest net income", "S116", [positive("S116")], false, "Financials");
    add("Strong revenue growth", "S182", [positive("S182", 20)], false, "Financials");
    add("High dividend yield", "S259", [positive("S259", 3)], false, "Dividends");
    add("High capital efficiency", "S233", [positive("S233", 20)], false, "Quality");
    add("Bullish and undervalued", "S168", [positive("S168"), below("S168", 20), {...positive("S038"), reference:"S097.200"}], true, "Valuation");
  } else if (asset === "etf") {
    add("All ETFs", by);
    add("Largest funds", "E107", [positive("E107", 10e9)]);
    add("Low expenses", "E109", [{key:"E109", op:"lte", value:0.1}], true, "Fund");
    add("High cash yield", "E909", [positive("E909", 4)], false, "Distributions");
    add("Top performers", "change", [], false, "Performance");
    add("Above 200-day average", "S041", [{...positive("S038"),reference:"S097.200"}]);
  } else if (scope) {
    add("All bonds", by, [], ascending, "Holdings");
    if (publishedFields) {
      add("Highest coupon", "B082", [positive("B082")], false, "Holdings");
      add("Long maturity", "B907", [positive("B907", 10)], false, "Holdings");
    } else {
      add("Highest yield", "B922", [positive("B922")], false, "Holdings");
      add("Short duration", "B924", [below("B924", 5)], true, "Risk");
    }
    add("Largest positions", "B928", [], false, "Exposure");
    add("Below par", "B921", [below("B921",100)], true, "Holdings");
  } else {
    add("All bonds", by, [], ascending, "Terms");
    add("Highest coupon", "B082", [positive("B082")], false, "Terms");
    add("Long maturity", "B907", [positive("B907", 10)], false, "Terms");
    add("Largest outstanding", "B069", [positive("B069")], false, "Terms");
    add("Recent buybacks", "B905", [positive("B019")], false, "Buybacks");
  }
  return results;
}
