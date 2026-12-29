// Optional smoke test against a running local server. Counts distinct picker entries, including Vane extras.
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import { allFields, formatValue, isSelectableMetric, matchesRule, metricsFor, metricValue, precision } from "../../web/src/features/screener/catalog.ts";

async function get(path) {
  const response = await fetch("http://127.0.0.1:8765/api/screener" + path, {signal: AbortSignal.timeout(50000)});
  assert.equal(response.status, 200, path);
  return response.json();
}

for (const [asset, scope] of [["stock", ""], ["etf", ""], ["bond", ""], ["bond", "LQD"], ["bond", "HYG"]]) {
  const args = new URLSearchParams({asset});
  if (asset !== "bond") args.set("symbols", readFileSync(new URL("./reference-" + asset + "s.txt", import.meta.url), "utf8").trim());
  if (scope) args.set("fund", scope);
  const snapshot = await get("?" + args);
  assert.equal(snapshot.asset, asset);
  assert.equal(snapshot.scope ?? "", scope);
  assert(!snapshot.stale);
  const {rows, as_of} = snapshot;
  assert(rows.length > 0 && new Set(rows.map(r => r.symbol)).size === rows.length);
  if (asset !== "bond") {
    const bySymbol = new Map(rows.map(r => [r.symbol, r]));
    for (const row of rows) row.metrics.S075 = row.pattern;
    let offset = 0;
    while (offset != null) {
      const details = await get("/details?" + args + "&as_of=" + as_of + "&offset=" + offset);
      assert.equal(details.as_of, as_of);
      assert.equal(details.asset, asset);
      for (const [symbol, item] of Object.entries(details.items)) {
        Object.assign(bySymbol.get(symbol).metrics, item.metrics);
      }
      assert(details.next == null || details.next > offset);
      offset = details.next;
    }
  }

  const catalog = metricsFor(asset, scope);
  const ids = new Set(catalog.map(m => m.id));
  assert.equal(ids.size, catalog.length);
  const seen = new Set();
  for (const row of rows) {
    for (const [key, raw] of Object.entries(row.metrics)) {
      if (raw == null) continue;
      const field = allFields.get(key);
      const context = [asset, scope, row.symbol, key, raw].join(" ");
      assert(field && ids.has(field.metric.id), "Undeclared field " + context);
      if (!isSelectableMetric(field.metric)) continue;
      const v = metricValue(row, key);
      assert(v != null, "UI rejected " + context);
      assert.notEqual(formatValue(key, v), "—", context);
      if (field.metric.unit === "flag") assert([0, 1].includes(v), context);
      if (field.metric.unit === "date") assert.equal(formatValue(key, v), raw, context);
      if (field.metric.unit === "time") assert(v >= 0 && v < 86400, context);
      const test = typeof v === "string" ? {value: 0, choices: [v]} : {value: Number(v.toFixed(precision(key)))};
      assert(matchesRule(row, {key, op: "eq", ...test}), "Self-match failed " + context);
      seen.add(field.metric.id);
    }
  }
  console.log(scope || asset, as_of, rows.length, "rows,", seen.size, "picker entries with observations, including extra fields");
}
