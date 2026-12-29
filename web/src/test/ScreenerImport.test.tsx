import { expect, it } from "vitest";
import { importFields, maxImportBytes, parseImport, templateCsv } from "../features/screener/importValues";
import { matchesRule } from "../features/screener/catalog";

const asOf = "2026-12-28";
const symbols = ["ABC", "BRK-B"];
const stock = (csv: string) => parseImport(csv, "stock", asOf, symbols);

it("keeps all original CSV IDs in the templates", () => {
  for (const [asset, count] of [["stock", 25], ["etf", 4], ["bond", 53]] as const) {
    const ids = importFields(asset).map(m => m.id);
    expect(new Set(ids).size).toBe(count);
    expect(ids.every(id => /^[SEB]\d{3}$/.test(id))).toBe(true);
  }
});

it("round-trips each asset template with only the supplied cells", () => {
  for (const [asset, symbol, heading] of [
    ["stock", "ABC", "symbol"], ["etf", "XYZ", "symbol"], ["bond", "TESTCUSIP", "CUSIP"],
  ] as const) {
    const fields = importFields(asset);
    const count = fields.length;
    expect(count).toBeGreaterThan(0);
    const template = templateCsv(asset, asOf, [symbol]);
    expect(template).toContain('"' + heading + '","as_of"');
    for (const f of fields) expect(template).toContain(f.id + " " + f.name);
    const values = fields.map(f => {
      if (f.unit === "text") return "ABCDEF";
      if (f.unit === "date") return "2024-02-29";
      if (f.unit === "flag") return "no";
      return "10";
    });
    const csv = template.split("\r\n")[0] + "\r\n" + [symbol, asOf, ...values].join(",");
    const parsed = parseImport(csv, asset, asOf, [symbol]);
    expect(parsed).toMatchObject({rows: 1, cells: count, fields: count});
    expect(Object.keys(parsed.values[symbol])).toEqual(fields.map(f => f.id));
    expect(() => parseImport(template, asset, asOf, [symbol])).toThrow(/Fill at least one/);
  }
});

it("preserves quoted commas, doubled quotes, line breaks, a BOM and missing cells", () => {
  const result = stock('\uFEFFsymbol,as_of,S003,S019,S015\r\n' +
    'abc,2026-12-28,"A ""quoted"",\r\nplace",false,-4.25%\r\n' +
    'BRK.B,2026-12-28,,YES,\r\n');
  expect(result).toEqual({
    rows: 2, fields: 3, cells: 4,
    values: {ABC: {S003: 'A "quoted", place', S019: 0, S015: -4.25}, "BRK-B": {S019: 1}},
  });
});

it("matches dates, categories, zero and negative values using the regular screener predicates", () => {
  const {values} = stock("S012,as_of,S003,S011,S019,S015,symbol\n" +
    "2001-05-01,2026-12-28,United States,2e6,0,-5,ABC");
  const sample = {price: 25, metrics: values.ABC};
  expect(matchesRule(sample, {key: "S012", op: "lt", value: Date.parse("2024-01-01") / 86400000})).toBe(true);
  expect(matchesRule(sample, {key: "S003", op: "eq", value: 0, choices: ["United States"]})).toBe(true);
  expect(matchesRule(sample, {key: "S011", op: "eq", value: 2_000_000})).toBe(true);
  expect(matchesRule(sample, {key: "S019", op: "eq", value: 0})).toBe(true);
  expect(matchesRule(sample, {key: "S015", op: "lte", value: -5})).toBe(true);
  expect(matchesRule(sample, {key: "S189", op: "eq", value: 0})).toBe(false);
});

it("uses the bond CUSIP and preserves rating modifiers", () => {
  const result = parseImport("cusip,as_of,B045,B001\nTESTCUSIP,2026-12-28,AA+,98.13%", "bond", asOf, ["TESTCUSIP"]);
  expect(result.values.TESTCUSIP).toEqual({B045: "AA+", B001: 98.13});
  expect(() => parseImport("symbol,as_of,B045\nTESTCUSIP,2026-12-28,AA+", "bond", asOf, ["TESTCUSIP"]))
    .toThrow(/Unsupported column/);
});

it.each([
  ["S038", "123", /Unsupported/],
  ["E004", "ABCDEF", /Unsupported/],
  ["__proto__", "ABCDEF", /Unsupported/],
  ["S012 IPO offer price", "1999-01-01", /Unsupported/],
  ["S012", "2025-02-29", /valid YYYY/],
  ["S019", "maybe", /yes or no/],
  ["S014", "2.4", /whole number/],
  ["S013", "-3", /positive/],
  ["S002", "A123", /six-letter/],
  ["S011", "=1+2", /finite number/],
  ["S015", "Infinity", /finite number/],
  ["S015", "1e999", /finite number/],
  ["S011", "0x100", /finite number/],
  ["S003", '"missing', /closing quote/],
  ["S003", '"invalid"quote', /quotation marks/],
] as const)("rejects invalid column or value %s · %s", (header, value, reason) => {
  expect(() => stock("symbol,as_of," + header + "\nABC," + asOf + "," + value)).toThrow(reason);
});

it("rejects duplicate columns, duplicate normalized tickers, malformed rows and a second mismatched record", () => {
  const initial = "symbol,as_of,S013\nABC," + asOf + ",50\n";
  expect(() => stock(initial + "abc," + asOf + ",49")).toThrow(/Duplicate ABC/);
  expect(() => stock(initial + "XYZ," + asOf + ",49")).toThrow(/Unknown symbol/);
  expect(() => stock(initial + "BRK-B,2026-12-27,49")).toThrow(/as_of must be/);
  expect(() => stock(initial + "BRK-B," + asOf)).toThrow(/Expected 3/);
  expect(() => stock("symbol,as_of,S013,S013 IPO offer price")).toThrow(/Duplicate column/);
  expect(() => stock("symbol,S013")).toThrow(/Include/);
  expect(() => stock("x".repeat(maxImportBytes + 1))).toThrow(/1 MiB/);
});
