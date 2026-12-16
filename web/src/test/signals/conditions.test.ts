import { expect, it } from "vitest";
import { analyzeConditions, horizons, matchesThreshold, type Rule } from "../../features/signals/conditions";
import type { Observation } from "../../lib/market";

function weekdays(start: string, end: string, prices: Record<string, number> = {}) {
  const points: Observation[] = [];
  for (let ms = Date.parse(start); ms <= Date.parse(end); ms += 86_400_000) {
    const d = new Date(ms);
    if (d.getUTCDay() === 0 || d.getUTCDay() === 6) continue;
    const date = d.toISOString().slice(0, 10);
    points.push({date, value: prices[date] ?? 100});
  }
  return points;
}

const trigger: Rule[] = [{metric: "vix", op: "above", value: 25}];
const vixAt = (...dates: string[]) => dates.map(date => ({date, value: 30}));

it("uses the pre-1990 VXO proxy and never substitutes it for VIX after the switch", () => {
  const spx = weekdays("1989-12-26", "1991-01-04", {"1989-12-29":80});
  const vxo = vixAt("1989-12-29", "1990-01-01", "1990-01-02");
  const vix = [...vixAt("1989-12-28"), {date:"1990-01-02", value:17.24}, ...vixAt("1990-01-03")];
  const study = analyzeConditions({spx, vix, vxo}, trigger, true);
  expect(study.prices[0].date).toBe("1989-12-29");
  expect(study.context.vix).toMatchObject({days:3, matches:2});
  expect(study.episodes.map(e => e.date)).toEqual(["1989-12-29","1990-01-03"]);
  expect(study.episodes[0].forward[12]?.returnPct).toBe(25);
  expect(study.episodes[1].forward[12]?.excluded).toBe(true);
  expect(analyzeConditions({spx, vix}, trigger).start).toBe("1990-01-02");
});

it("uses pre-1986 SPX peaks for the first VXO session and the full chart for drawdown alone", () => {
  const spx = weekdays("1984-12-31","1986-01-31", {"1985-11-05":120});
  const vxo = vixAt("1986-01-02");
  const rule:Rule = {metric:"drawdown", op:"below", value:-10};
  const study = analyzeConditions({spx, vxo}, [rule, ...trigger]);
  expect(study.episodes[0].date).toBe("1986-01-02");
  expect(study.episodes[0].readings.drawdown).toBeCloseTo(-16.6667);
  expect(study.prices[0].date).toBe("1986-01-02");
  expect(analyzeConditions({spx, vxo}, [rule]).prices[0].date).toBe("1984-12-31");
});

it("keeps the March 1933 exchange closure inside one episode and its forward returns", () => {
  const spx = weekdays("1932-01-01","1934-04-02", {"1933-03-03":80, "1933-03-15":90})
    .filter(p => p.date <= "1933-03-03" || p.date >= "1933-03-15");
  const study = analyzeConditions({spx}, [{metric:"drawdown", op:"below", value:-5}]);
  expect(study.matches).toBe(2);
  expect(study.episodes).toHaveLength(1);
  expect(study.episodes[0].forward[12]?.returnPct).toBe(25);
});

it("allows the NYSE four-day weeks in 1968 without adding trading sessions", () => {
  const spx = weekdays("1967-12-28","1969-01-06", {"1968-01-02":80, "1969-01-02":85})
    .filter(p => !p.date.endsWith("-01-01"))
    .filter(p => p.date < "1968-06-12" || p.date > "1968-12-31" || new Date(p.date).getUTCDay() !== 3);
  const rule:Rule = {metric:"drawdown", op:"below", value:-10};
  expect(analyzeConditions({spx}, [rule]).episodes[0].date).toBe("1969-01-02");
  const study = analyzeConditions({spx, cape:[{date:"1967-10-01",value:16}]},
    [{metric:"cape", op:"above", value:10}]);
  expect(study.episodes[0].forward[12]?.date).toBe("1969-01-02");
});

it("measures each filter on its own eligible days even when there are no shared matches", () => {
  const spx = weekdays("2024-03-28", "2024-04-11");
  const vix = spx.map(({date},i) => ({date, value:10 + i * 2}));
  const cape = [{date:"2024-01-01", value:35}];
  const rules: Rule[] = [{metric:"cape", op:"below", value:35}, {metric:"vix", op:"above", value:20}];
  const study = analyzeConditions({spx,vix,cape}, rules);
  expect(study.matches).toBe(0);
  expect(study.context.vix).toEqual({
    start:"2024-03-28", end:"2024-04-11", days:11, matches:5, low:12, median:20, high:28,
  });
  expect(study.context.cape).toMatchObject({start:"2024-04-01", days:9, matches:0, median:35});
  expect(analyzeConditions({spx,vix}, [rules[1]], true).context.vix).toEqual(study.context.vix);
});

it("counts a Friday and Monday as one episode, requiring all readings at the same close", () => {
  const spx = weekdays("2024-04-04", "2024-04-15");
  const vix = vixAt("2024-04-05", "2024-04-08", "2024-04-10", "2024-04-11", "2024-04-12");
  vix[3].value = 25;
  const cape = [{date: "2024-01-01", value: 36}, {date: "2024-04-01", value: 10}];
  const studies = analyzeConditions({spx, vix, cape}, [...trigger, {metric: "cape", op: "above", value: 35}]);
  expect(studies).toMatchObject({start: "2024-04-05", end: "2024-04-12", sessions: 5, matches: 4});
  expect(studies.episodes.map(e => e.date)).toEqual(["2024-04-05", "2024-04-10", "2024-04-12"]);
  expect(studies.episodes[0].readings).toEqual({vix: 30, cape: 36});
  expect(studies.summary[1].count).toBe(0);
});

it("lags CAPE by calendar month and never carries stale releases through missing months", () => {
  const spx = weekdays("2024-02-01", "2024-06-28");
  const cape = [{date: "2024-01-01", value: 36}, {date: "2024-03-01", value: 37}];
  const rules: Rule[] = [{metric: "cape", op: "above", value: 35}];
  const valuation = analyzeConditions({spx, cape}, rules);
  expect(valuation.episodes.map(p => p.date)).toEqual(["2024-04-01", "2024-06-03"]);
  expect(valuation.context.cape).toMatchObject({start:"2024-04-01", end:"2024-06-28", days:42, matches:42});
});

it("keeps exact thresholds out of both directions despite rounding noise", () => {
  for (const op of ["above", "below"] as const) {
    const rule: Rule = {metric:"drawdown", op, value:-10};
    expect(matchesThreshold(-10, rule)).toBe(false);
    expect(matchesThreshold(-10 + 1e-12, rule)).toBe(false);
    expect(matchesThreshold(-10 - 1e-12, rule)).toBe(false);
    expect(matchesThreshold(-9.99, rule)).toBe(op === "above");
    expect(matchesThreshold(-10.01, rule)).toBe(op === "below");
  }
});

it("requires the full rolling SPX window and evaluates negative drawdowns strictly", () => {
  const spx = weekdays("2023-01-02", "2024-06-10", {
    "2023-11-01": 120, "2024-06-03": 90, "2024-06-04": 89, "2024-06-05": 92,
  });
  const rule: Rule = {metric: "drawdown", op: "below", value: -25};
  const result = analyzeConditions({spx}, [rule]);
  expect(result.matches).toBe(1);
  expect(result.episodes[0].date).toBe("2024-06-04");
  expect(result.episodes[0].readings.drawdown).toBeCloseTo(-25.833333);
  const reverse = analyzeConditions({spx}, [{...rule, op:"above"}]);
  expect(result.context.drawdown?.matches).toBe(1);
  expect(result.context.drawdown!.low).toBeGreaterThanOrEqual(0);
  expect(result.context.drawdown!.high).toBeGreaterThan(0);
  expect(reverse.matches + result.matches).toBe(result.sessions - 1); // Exactly 25% matches neither.
  expect(analyzeConditions({spx: spx.slice(-239)}, [rule]).sessions).toBe(0);
  expect(analyzeConditions({spx}, [rule, ...trigger]).sessions).toBe(0);
});

it("measures price return from the signal close and drawdown from each subsequent closing high", () => {
  const spx = weekdays("2024-01-31", "2029-01-31", {
    "2024-02-02": 125, "2024-02-05": 90, "2024-02-29": 120, "2024-07-31": 80,
  });
  const result = analyzeConditions({spx, vix: vixAt("2024-01-31")}, trigger);
  const {forward} = result.episodes[0];
  expect(forward[1]).toEqual({date: "2024-02-29", returnPct: 20, drawdown: -28});
  expect(forward[6]).toEqual({date: "2024-07-31", returnPct: -20, drawdown: -36});
  expect(forward[12]).toEqual({date: "2025-01-31", returnPct: 0, drawdown: -36});
  expect(forward[60]).toEqual({date: "2029-01-31", returnPct: 0, drawdown: -36});
  expect(result.summary[12].positivePct).toBe(0);
  expect(result.summary[1].positivePct).toBe(100);
});

it("summarizes only complete windows, filtering overlaps independently per horizon", () => {
  const spx = weekdays("2024-01-02", "2025-03-04", {
    "2024-02-02": 120, "2024-02-12": 90, "2024-03-04": 108,
  });
  const vix = vixAt("2024-01-02", "2024-01-10", "2024-02-02", "2025-03-03");
  const all = analyzeConditions({spx, vix}, trigger);
  expect(all.summary[1]).toMatchObject({count: 3, excluded: 0, median: -10, worst: -10, worstDrawdown: -25});
  expect(all.summary[1].positivePct).toBeCloseTo(100 / 3);
  const result = analyzeConditions({spx, vix}, trigger, true);
  expect(result.episodes).toHaveLength(4);
  expect(result.episodes[1].forward[1]).toMatchObject({date: "2024-02-12", excluded: true, returnPct: -10});
  expect(result.episodes[2].forward[1]?.excluded).toBeUndefined();
  expect(result.episodes[3].forward[1]).toBeNull();
  expect(result.summary[1]).toEqual({
    count: 2, excluded: 1, median: 5, positivePct: 50, worst: -10, medianDrawdown: -12.5, worstDrawdown: -25,
  });
  expect(result.summary[6]).toMatchObject({count: 1, excluded: 2});
  expect(result.summary[12]).toMatchObject({count: 1, excluded: 2});
  expect(result.summary[60]).toEqual({
    count: 0, excluded: 0, median: null, positivePct: null, worst: null, medianDrawdown: null, worstDrawdown: null,
  });
});

it("rejects long gaps and sparse returns without discarding earlier complete windows", () => {
  const spx = weekdays("2024-01-02", "2024-10-31").filter(p => p.date < "2024-03-01" || p.date > "2024-03-15");
  const gapped = analyzeConditions({spx, vix: spx}, trigger);
  expect(gapped.episodes.map(e => e.date)).toEqual(["2024-01-02", "2024-03-18"]);
  expect(gapped.episodes[0].forward[1]).toBeTruthy();
  expect(gapped.episodes[0].forward[6]).toBeNull();
  expect(gapped.episodes[1].forward[6]).toBeTruthy();
  const sparse = spx.filter((_, i) => i % 4 === 0);
  expect(analyzeConditions({spx: sparse, vix: spx}, trigger).summary[1].count).toBe(0);
});

it("never reports a match without filters, a required source or valid SPX prices", () => {
  const spx = weekdays("2024-03-01", "2024-03-31");
  for (const result of [
    analyzeConditions({spx}, []), analyzeConditions({spx}, trigger),
    analyzeConditions({spx: [{date: "2024-03-01", value: 0}], vix: spx}, trigger),
    analyzeConditions({spx, vix: [{date: "2024-03-01", value: Infinity}]}, trigger),
  ]) {
    expect(result).toMatchObject({start: null, end: null, sessions: 0, matches: 0, episodes: []});
    expect(horizons.map(h => result.summary[h].count)).toEqual([0, 0, 0, 0]);
  }
});
