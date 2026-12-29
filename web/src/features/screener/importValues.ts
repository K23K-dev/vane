import { metricsFor, type Metric, type Values } from "./catalog";
import type { Asset } from "./screen";

export const maxImportBytes = 1_048_576;

export function importFields(asset: Asset) {
  return metricsFor(asset).filter(metric => metric.group === "Imported data")
    .map(metric => ({...metric, id: metric.id.replace(/\.csv$/, "")})).sort((a,b) => a.id.localeCompare(b.id));
}

export function templateCsv(asset: Asset, asOf: string, symbols: string[], holdings = false) {
  const fields = importFields(asset);
  const headings = [holdings ? "holding_id" : asset === "bond" ? "CUSIP" : "symbol", "as_of", ...fields.map(f => f.id + " " + f.name)];
  const headers = headings.map(h => '"' + h.replaceAll('"', '""') + '"').join(",");
  const empty = ",".repeat(fields.length);
  return [headers, ...symbols.map(s => s + "," + asOf + empty)].join("\r\n");
}

// Parse locally. Commas, doubled quotes and record delimiters inside quoted fields
// must never shift a value to a neighboring metric or security.
function records(csv: string, maxColumns: number, maxRows: number) {
  const rows: string[][] = [];
  let row: string[] = [], field = "", quoted = false, closed = false;
  const finishField = () => {
    row.push(field.trim());
    if (row.length > maxColumns) throw new Error("Too many columns. Check separators and duplicate headers.");
    field = "";
    closed = false;
  };
  for (let i = 0; i <= csv.length; i++) {
    const c = i === csv.length ? "\n" : csv[i];
    if (quoted) {
      if (c !== '"') field += c;
      else if (csv[i + 1] === '"') { field += '"'; i++; }
      else { quoted = false; closed = true; }
    } else if (c === "," || c === "\n" || c === "\r") {
      finishField();
      if (c !== ",") {
        if (row.some(Boolean)) rows.push(row);
        if (rows.length > maxRows) throw new Error("More rows than the current list. Check for duplicate symbols.");
        if (c === "\r" && csv[i + 1] === "\n") i++;
        row = [];
      }
    } else if (c === '"' && !field && !closed) quoted = true;
    else if (closed && /\s/.test(c)) continue;
    else if (c === '"' || closed) throw new Error("Check quotation marks on record " + (rows.length + 1) + ".");
    else field += c;
  }
  if (quoted) throw new Error("Missing closing quote on record " + (rows.length + 1) + ".");
  return rows;
}

function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function readValue(metric: Metric, input: string, symbol: string): number | string {
  const problem = (detail: string) => new Error(symbol + " · " + metric.id + " " + metric.name + " · " + detail);
  switch (metric.unit) {
    case "flag":
      if (/^(1|yes|true)$/i.test(input)) return 1;
      if (/^(0|no|false)$/i.test(input)) return 0;
      throw problem("Use yes or no.");
    case "date":
      if (!validDate(input)) throw problem("Use a valid YYYY-MM-DD date.");
      return input;
    case "text": {
      const text = input.replace(/\s+/g, " ");
      if (text.length > 160) throw problem("Use up to 160 characters.");
      if (["S002", "E004", "B007"].includes(metric.id)) {
        if (!/^[a-z]{6}$/i.test(text)) throw problem("Use a six-letter CFI code.");
        return text.toUpperCase();
      }
      return text;
    }
    default: {
      const raw = metric.unit === "percent" ? input.replace(/%$/, "") : input;
      const value = Number(raw);
      if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(raw)
          || !Number.isFinite(value) || Math.abs(value) > Number.MAX_SAFE_INTEGER) {
        throw problem("Enter a finite number without currency signs or thousands separators.");
      }
      if ((metric.unit === "shares" || metric.id === "S014") && (!Number.isInteger(value) || value < 0)) {
        throw problem("Use a nonnegative whole number.");
      }
      if (metric.id === "S013" && value <= 0) throw problem("Price must be positive.");
      return value;
    }
  }
}

export function parseImport(csv: string, asset: Asset, asOf: string, symbols: string[], holdings = false) {
  if (new Blob([csv]).size > maxImportBytes) throw new Error("Use a CSV of 1 MiB or less.");
  if (csv.includes("\u0000")) throw new Error("Use UTF-8 CSV text.");
  const metrics = importFields(asset);
  const known = new Map<string, Metric>();
  for (const metric of metrics) {
    known.set(metric.id, metric);
    known.set((metric.id + " " + metric.name).toUpperCase(), metric);
  }
  const [head, ...rows] = records(csv.replace(/^\uFEFF/, ""), metrics.length + 2, symbols.length + 1);
  const key = holdings ? "holding_id" : asset === "bond" ? "CUSIP" : "symbol";
  if (!head?.length) throw new Error("Start with the template or paste CSV text.");
  const seenHeaders = new Set<string>();
  const columns = head.map(header => {
    const label = header.toUpperCase();
    const metric = known.get(label);
    const id = metric?.id ?? label;
    if (id !== key.toUpperCase() && id !== "AS_OF" && !metric) {
      throw new Error("Unsupported column “" + header.slice(0, 50) + "”. Use the IDs in this template.");
    }
    if (seenHeaders.has(id)) throw new Error("Duplicate column " + id + ".");
    seenHeaders.add(id);
    return metric;
  });
  const symbolIndex = head.findIndex(h => h.toUpperCase() === key.toUpperCase());
  const dateIndex = head.findIndex(h => h.toLowerCase() === "as_of");
  if (symbolIndex < 0 || dateIndex < 0 || head.length < 3) {
    throw new Error("Include " + key + ", as_of and at least one imported field ID.");
  }
  const normalize = (s: string) => s.toUpperCase().replace(".", "-");
  const allowed = new Map(symbols.map(s => [normalize(s), s]));
  const seenSymbols = new Set<string>();
  const used = new Set<string>();
  const values: Record<string, Values> = Object.create(null);
  let cells = 0;
  rows.forEach((row, index) => {
    const where = "Record " + (index + 2) + " · ";
    if (row.length !== head.length) throw new Error(where + "Expected " + head.length + " columns.");
    const symbol = allowed.get(normalize(row[symbolIndex]));
    if (!symbol) throw new Error(where + "Unknown " + key + " “" + row[symbolIndex].slice(0, 30) + "” for this list.");
    if (seenSymbols.has(symbol)) throw new Error(where + "Duplicate " + symbol + ".");
    seenSymbols.add(symbol);
    if (row[dateIndex] !== asOf || !validDate(row[dateIndex])) throw new Error(symbol + " · as_of must be " + asOf + ".");
    columns.forEach((metric, i) => {
      if (!metric || row[i] === "") return;
      (values[symbol] ??= {})[metric.id] = readValue(metric, row[i], symbol);
      used.add(metric.id);
      cells++;
    });
  });
  if (!cells) throw new Error("Fill at least one imported field before applying.");
  return {values, cells, fields: used.size, rows: Object.keys(values).length};
}
