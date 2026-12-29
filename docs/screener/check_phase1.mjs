// Optional end-to-end check. Requires a running local Vane instance and may warm its feed cache.
// From the repo root run node --experimental-strip-types docs/screener/check_phase1.mjs
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {catalog, fields, matchesRule, metricValue} from "../../web/src/features/screener/catalog.ts";

assert.equal(catalog.length, 58);
assert.equal(fields.size, 143);
const guide = readFileSync(new URL("./phase-1.md", import.meta.url), "utf8").split(/\r?\n/);
for (const metric of catalog) {
  const row = guide.find(line => line.startsWith("| `" + metric.id + "` |"));
  assert(row?.includes("| " + metric.name + " | " + metric.short + " |"), "Review " + metric.id + " in phase-1.md");
  for (const suffix of Object.keys(metric.variants)) {
    if (suffix) assert(row.includes("`" + suffix + "`"), "Undocumented variant " + metric.id + suffix);
  }
}
for (const asset of ["stock", "etf"]) {
  const args = new URLSearchParams({asset});
  if (asset !== "bond") args.set("symbols", readFileSync(new URL("./reference-" + asset + "s.txt", import.meta.url), "utf8").trim());
  const response = await fetch("http://127.0.0.1:8765/api/screener?" + args, {
    signal: AbortSignal.timeout(30000),
  });
  assert.equal(response.status, 200);
  const data = await response.json();
  assert.equal(data.asset, asset);
  assert.equal(data.dates.at(-1), data.as_of);
  assert.equal(new Set(data.rows.map(r => r.symbol)).size, data.rows.length);
  const populated = new Set();
  let missing = 0;
  for (const row of data.rows) {
    for (const key of Object.keys(row.metrics)) assert(fields.has(key), "Unknown API field " + key);
    for (const key of fields.keys()) {
      const value = metricValue(row, key);
      if (value == null) {
        missing++;
        assert.equal(matchesRule(row, {key, op: "gte", value: 0}), false);
        continue;
      }
      populated.add(key);
      const yes = matchesRule(row, {key, op: "gte", value: 0});
      assert.notEqual(yes, matchesRule(row, {key, op: "lt", value: 0}));
    }
    if (asset === "etf") {
      assert.equal(row.pe, null);
      assert.equal(row.eps_growth, null);
    }
  }
  const uncovered = [...fields.keys()].filter(key => !populated.has(key));
  const example = data.rows.filter(r => matchesRule(r, {key: "S038", op: "gt", reference: "S097.200", value: 0})
    && matchesRule(r, {key: "S096", op: "between", value: 40, upper: 65})).length;
  console.log(asset, data.as_of, {
    rows: data.rows.length, universe: data.universe_size, fields: populated.size, missing, uncovered,
    stale: data.stale, warnings: data.warnings, aboveSMA200withRSI40to65: example,
  });
  if (data.partial || data.stale || data.rows.length !== data.universe_size || uncovered.length) process.exitCode = 1;
}
