import { drawdownPct } from "../../charts/drawdown";
import { hasSessionCoverage, hasSessionGap } from "../../charts/equitySessions";
import { validDate } from "../../lib/format";
import type { Observation } from "../../lib/market";
import { anniversary, cagrPct } from "../../lib/returns";

export const horizons = [1, 3, 5, 10] as const;
type Horizon = typeof horizons[number];
export type Metric = "drawdown" | "vix";
export type Rule = { metric: Metric; op: "above" | "below"; value: number };
type Histories = { spx: Observation[]; vix?: Observation[]; vxo?: Observation[] };
export type Outcome = { date: string; returnPct: number; cagr: number; drawdown: number; excluded?: boolean };
export type Episode = {
  date: string;
  forward: Record<Horizon, Outcome | null>;
};
type Summary = {
  count: number;
  median: number | null;
  medianCagr: number | null;
  positivePct: number | null;
  worst: number | null;
  medianDrawdown: number | null;
  worstDrawdown: number | null;
};
export type RuleContext = {
  days:number; matches:number;
  low:number; median:number; high:number;
};
export type ConditionsResult = {
  prices: Observation[];
  context: Partial<Record<Metric, RuleContext>>;
  sessions: number;
  episodes: Episode[];
  summary: Record<Horizon, Summary>;
};

function validHistory(history: Observation[] = []) {
  let previous = "";
  return history.filter(({date, value}) => {
    if (date <= previous || !validDate(date) || !Number.isFinite(value) || value <= 0) return false;
    previous = date;
    return true;
  });
}

function volatilityByDate({vxo, vix}: Histories) {
  // Never fill a missing modern VIX close with VXO.
  const values = new Map<string, number>();
  for (const p of validHistory(vxo)) if (p.date < "1990-01-01") values.set(p.date, p.value);
  for (const p of validHistory(vix)) if (p.date >= "1990-01-01") values.set(p.date, p.value);
  return values;
}

function outcomes(spx: Observation[], times: number[], start: number) {
  const forward: Episode["forward"] = {1: null, 3: null, 5: null, 10: null};
  const initial = spx[start].value;
  let peak = initial, drawdown = 0, i = start;
  // Walk once through all horizons, including drawdowns from intervening peaks.
  for (const years of horizons) {
    const target = anniversary(times[start], years);
    while (times[i] < target) {
      i++;
      if (i >= times.length || hasSessionGap(times[i - 1], times[i])) return forward;
      peak = Math.max(peak, spx[i].value);
      drawdown = Math.min(drawdown, drawdownPct(spx[i].value, peak));
    }
    // Reject sparse samples even if no individual gap exceeds a week.
    if (!hasSessionCoverage(i - start, 240 * years - 5, times[start], times[i])) continue;
    const cagr = cagrPct(spx[i].value / initial, times[start], times[i]);
    if (cagr == null) continue;
    forward[years] = {
      date: spx[i].date,
      returnPct: 100 * (spx[i].value - initial) / initial,
      cagr, drawdown,
    };
  }
  return forward;
}

function quantile(sorted: number[], fraction: number) {
  const pos = (sorted.length - 1) * fraction;
  const left = Math.floor(pos);
  return sorted[left] + (sorted[Math.ceil(pos)] - sorted[left]) * (pos - left);
}

function summarize(episodes: Episode[], horizon: Horizon, nonOverlapping: boolean): Summary {
  const returns: number[] = [], cagrs: number[] = [], drawdowns: number[] = [];
  let lastEnd = "", positive = 0;
  for (const {date, forward} of episodes) {
    const result = forward[horizon];
    if (!result) continue;
    // Only complete windows compete for space, independently per horizon.
    // One close can end one holding period and start the next.
    if (nonOverlapping && date < lastEnd) {
      result.excluded = true;
      continue;
    }
    lastEnd = result.date;
    returns.push(result.returnPct);
    cagrs.push(result.cagr);
    drawdowns.push(result.drawdown);
    if (result.returnPct > 0) positive++;
  }
  returns.sort((a, b) => a - b);
  cagrs.sort((a, b) => a - b);
  drawdowns.sort((a, b) => a - b);
  const count = returns.length;
  return {
    count, median: count ? quantile(returns, .5) : null, medianCagr: count ? quantile(cagrs, .5) : null,
    positivePct: count ? 100 * positive / count : null,
    worst: returns[0] ?? null, medianDrawdown: count ? quantile(drawdowns, .5) : null, worstDrawdown: drawdowns[0] ?? null,
  };
}

export function matchesThreshold(value: number, rule: Rule) {
  // Ignore floating-point noise when a drawdown lands exactly on the cutoff.
  const delta = value - rule.value;
  return rule.op === "above" ? delta > 1e-10 : delta < -1e-10;
}

export function analyzeConditions(histories: Histories, rules: Rule[], nonOverlapping = false): ConditionsResult {
  const spx = rules.length ? validHistory(histories.spx) : [];
  const times = spx.map(p => Date.parse(p.date));
  const volatility = rules.some(rule => rule.metric === "vix") ? volatilityByDate(histories) : undefined;
  const checks = rules.map(rule => ({...rule, values: [] as number[], hits: 0}));
  const episodes: Episode[] = [];
  let peak = 0, firstSession = 0, sessions = 0, previousMatch = false;
  for (let i = 0; i < spx.length; i++) {
    const {date, value: close} = spx[i];
    peak = Math.max(peak, close);
    let passes = true, available = true;
    for (const check of checks) {
      const value = check.metric === "drawdown" ? drawdownPct(close, peak) : volatility?.get(date);
      if (value == null) {
        available = false;
        passes = false;
        continue;
      }
      // Each rule's reference range covers all days it can evaluate, independently
      // of which other filters are enabled. The chart still requires every rule.
      check.values.push(check.metric === "drawdown" ? Math.abs(value) : value);
      if (matchesThreshold(value, check)) check.hits++;
      else passes = false;
    }
    if (available) {
      if (!sessions) firstSession = i;
      sessions++;
    }
    if (passes && (!previousMatch || hasSessionGap(times[i - 1], times[i]))) {
      episodes.push({date, forward: outcomes(spx, times, i)});
    }
    previousMatch = passes;
  }
  const context: ConditionsResult["context"] = {};
  for (const {metric, values, hits} of checks) {
    if (!values.length) continue;
    values.sort((a,b) => a - b);
    context[metric] = {days:values.length, matches:hits,
      low:quantile(values, .1), median:quantile(values, .5), high:quantile(values, .9)};
  }
  const summary = Object.fromEntries(horizons.map(h => [h, summarize(episodes, h, nonOverlapping)])) as Record<Horizon, Summary>;
  // Peaks from before volatility coverage still count toward each session’s all-time high.
  const prices = context.vix && firstSession > 0 ? spx.slice(firstSession) : spx;
  return {prices, context, sessions, episodes, summary};
}
