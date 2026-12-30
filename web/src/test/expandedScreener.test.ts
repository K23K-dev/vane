import { expect, it } from "vitest";
import { formatValue, matchesRule, metricValue, observable, pickerFields, pickerMetricsFor, type Rule } from "../features/screener/catalog";
import { etfIds } from "../features/screener/extended";
import { resultsCsv } from "../features/screener/ScreenTools";
import { measure, viewsFor, visibleColumns } from "../features/screener/screen";
import { parseImport, templateCsv } from "../features/screener/importValues";

it("isolates issuer, ETF and bond lists while sharing daily measures", () => {
  const ids = (asset: "stock" | "etf" | "bond", scope = "") => pickerMetricsFor(asset, scope).map(m => m.id);
  expect(ids("stock")).toEqual(expect.arrayContaining(["S162", "S096", "S041", "S909"]));
  expect(ids("etf")).toEqual(expect.arrayContaining(["E109", "S096", "S041", "S909"]));
  expect(ids("etf")).not.toContain("S162");
  expect(ids("stock")).not.toContain("E109");
  expect(ids("bond")).not.toContain("S096");
  expect(ids("bond")).not.toContain("B922");
  expect(ids("bond", "HYG")).not.toContain("B028");
  expect(ids("bond", "LQD")).toEqual(expect.arrayContaining(["B015", "B082", "B922", "B060"]));
  expect(visibleColumns("bond", "Terms", [{key: "B028", op: "show", value: 0}]).slice(0, 3))
    .toEqual(["symbol", "B905", "B028"]);
});

it("excludes every extended-hours field and ETF alias while keeping regular-session metrics", () => {
  const retired = Array.from({length: 17}, (_, i) => "S0" + (49 + i));
  const rules = retired.map((key): Rule => ({key, op: "show", value: 0}));
  for (const asset of ["stock", "etf"] as const) {
    const ids = pickerMetricsFor(asset).map(m => m.id);
    const views = viewsFor(asset);
    const columns = Object.values(views).flat();
    expect(views).not.toHaveProperty("Extended hours");
    expect(visibleColumns(asset, "Overview", rules)).toEqual(visibleColumns(asset, "Overview", []));
    for (const [index, key] of retired.entries()) {
      expect(ids).not.toContain(key);
      expect(ids).not.toContain("E0" + (42 + index));
      expect(etfIds).not.toHaveProperty(key);
      expect(pickerFields.has(key)).toBe(false);
      expect(columns).not.toContain(key);
    }
    expect(ids).toEqual(expect.arrayContaining(["S044", "S046", "S102", "S909"]));
    expect(pickerFields.get("S044")?.metric.group).toBe("Market data");
  }
});

it("excludes retired fields from the picker, comparison targets and extra columns", () => {
  const shared = [
    "S029", "S032", "S042", "S048", "S067", "S072", "S074", "S084",
    "S087", "S088", "S090", "S092", "S093", "S094", "S101", "S104",
  ];
  for (const [asset, removed] of [
    ["stock", [...shared, "S002", "S004", "S011", "S012", "S013", "S014", "S015", "S016", "S020", "S021", "S920",
      "S106", "S149", "S189", "S204", "S211", "S223", "S228", "S246", "S247", "S248", "S253"]],
    ["etf", [...shared, "E004", "E006", "E013", "E014", "E015", "E098"]],
    ["bond", ["B043", "B047", "B055", "B934", "B935", "B059", "B089", "B090"]],
  ] as const) {
    const scope = asset === "bond" ? "LQD" : "";
    const metrics = pickerMetricsFor(asset, scope);
    expect(metrics.some(m => ["Modeled scenarios", "Ratings", "Imported data"].includes(m.group))).toBe(false);
    const view = asset === "bond" ? "Holdings" : "Overview";
    const rules = removed.map((key): Rule => ({key, op: "show", value: 0}));
    expect(visibleColumns(asset, view, rules, scope)).toEqual(visibleColumns(asset, view, [], scope));
    const retired = new Set<string>(removed);
    expect(metrics.filter(m => retired.has(m.id))).toEqual([]);
    expect([...pickerFields.values()].filter(f => retired.has(f.metric.id))).toEqual([]);
  }
  const kept = ["S028", "S041", "S047", "S068", "S086", "S091", "S095", "S096", "S098", "S100"];
  expect(pickerMetricsFor("stock").map(m => m.id)).toEqual(expect.arrayContaining([...kept, "S109", "S124", "S219", "S239"]));
  expect(pickerMetricsFor("etf").map(m => m.id)).toEqual(expect.arrayContaining([...kept, "E007"]));
  expect(pickerMetricsFor("bond").map(m => m.id)).toContain("B007");
  expect(Object.keys(viewsFor("bond", "LQD"))).toEqual(["Holdings", "Call terms", "Exposure", "Risk"]);
  expect(visibleColumns("bond", "Call terms", [], "LQD")).toEqual(expect.arrayContaining(["B095", "B936"]));
});

it("checks both sessions against the reference for crossovers including prior ties", () => {
  const row = {price: 102, metrics: {"S097.200": 101}, previous: {S038: 103, "S097.200": 103}};
  const rule: Rule = {key: "S038", op: "up", value: 0, reference: "S097.200"};
  expect(matchesRule(row, rule)).toBe(true);
  expect(matchesRule({...row, price: 101}, rule)).toBe(false);
  expect(matchesRule({...row, price: 100}, {...rule, op: "down"})).toBe(true);
  expect(matchesRule(row, {...rule, op: "down", reference: undefined, value: 102.5})).toBe(true);
  for (const previous of [{S038: 99, "S097.200": null}, {"S097.200": 103, S038: null}, undefined]) {
    expect(observable({...row, previous}, rule)).toBe(false);
    expect(matchesRule({...row, previous}, rule)).toBe(false);
  }
});

it("formats times, dates, reported flags and small weights without timezone shifts", () => {
  const row = {price: null, metrics: {S032: 57599, S016: 0, B015: "2051-02-28", B009: "Note"}};
  for (const [key, display] of [["S032", "15:59:59"], ["S016", "No"], ["B015", "2051-02-28"]]) {
    expect(formatValue(key, metricValue(row, key))).toBe(display);
  }
  expect(formatValue("B928", 0.00415)).toBe("0.00415%");
  expect(matchesRule(row, {key: "B009", op: "eq", value: 0, choices: ["Bill", "Note"]})).toBe(true);
  expect(matchesRule(row, {key: "S016", op: "eq", value: 0})).toBe(true);
  expect(matchesRule(row, {key: "B028", op: "lte", value: 0})).toBe(false);
});

it("exports all selected fields with safe text, raw numeric signs and provenance", () => {
  const rows = measure({asset: "bond", as_of: "2026-12-28", dates: [], universe_size: 1, stale: false,
    rows: [{symbol: "LABCDE123", sector: "Finance", name: '=TEST("x")', price: null, pe: null, eps_growth: null,
      history: [], metrics: {B015: "2050-05-01", B922: -0.15}}]}, 1, []);
  const csv = resultsCsv(rows, "bond", ["symbol", "B015", "B922", "B010"], "2026-12-28", "file, A", "LQD");
  expect(csv).toContain('"Fund","Holding ID"');
  expect(csv).toContain(`"'=TEST(""x"")","Finance","file, A","2050-05-01","-0.15",""`);
});

it("keeps the issuer holding ID separate from CUSIPs when importing local data", () => {
  const symbols = ["LABCDE123"];
  const csv = "holding_id,as_of,B043\nLABCDE123,2026-12-28,ABC";
  expect(templateCsv("bond", "2026-12-28", symbols, true)).toContain('"holding_id"');
  expect(parseImport(csv, "bond", "2026-12-28", symbols, true).cells).toBe(1);
  expect(() => parseImport(csv, "bond", "2026-12-28", symbols)).toThrow(/Unsupported column/);
});
