import type { Bar, Pattern, Quality } from "./types";

export const CONTRACTION_RATIO = .8;

function volume(bar: Bar) {
  const v = bar.volume;
  return !bar.short_session && typeof v === "number" && Number.isFinite(v) && v > 0 ? v : undefined;
}

function median(values: number[]) {
  values.sort((a, b) => a - b);
  const mid = Math.floor(values.length / 2);
  return values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2;
}

// The reference window never includes the session or block being measured.
function typicalVolume(bars: Bar[], before: number) {
  const values: number[] = [];
  for (let i = before - 1; i >= 0 && values.length < 20; i--) {
    const v = volume(bars[i]);
    if (v) values.push(v);
  }
  if (values.length === 20) return median(values);
}

function volumeContraction(bars: Bar[], p: Pattern) {
  const last = p.status === "Breakout" || p.status === "Failed" ? p.end - 1 : p.end;
  const handle = p.kind.endsWith("flag") || p.kind === "Cup and handle";
  const first = Math.max(last - 4, handle ? p.pivot + 1 : p.start);
  const values: number[] = [];
  for (let i = first; i <= last; i++) {
    const v = volume(bars[i]);
    if (v) values.push(v);
  }
  if (values.length < 3) return;
  const baseline = typicalVolume(bars, first);
  if (baseline) return median(values) / baseline;
}

function fit(bars: Bar[], p: Pattern): Quality["fit"] {
  if ("turns" in p) {
    const edge = p.trigger < p.invalidation ? "high" : "low";
    const gap = Math.abs(bars[p.start][edge] - bars[p.pivot][edge]);
    const depth = Math.abs(bars[p.start][edge] - p.neckline.from);
    return gap > depth / 4 ? "Ambiguous" : "Clear";
  }
  if ("railFit" in p) return p.railFit;
  if ("rails" in p) {
    const width = p.rails[0].from - p.rails[1].from;
    const pole = Math.abs(bars[p.pivot].close - bars[p.start].close);
    return width > pole / 2 ? "Ambiguous" : "Clear";
  }
  const rim = bars[p.start].close;
  return Math.abs(rim - bars[p.pivot].close) > .02 * rim ? "Ambiguous" : "Clear";
}

// This is the only calculation that reads past the breakout. Keep its
// observation date separate and never use it to grade the original signal.
function followUp(bars: Bar[], end: number, level: number, direction: number, atr: number): Quality["followUp"] {
  let touch: number | undefined;
  for (let i = end + 1; i <= end + 5; i++) {
    if (!bars[i]) return {label: "Pending"};
    if ((bars[i].close - level) * direction <= 0) return {label: "Failed break", index: i};
    const wick = direction > 0 ? bars[i].low : bars[i].high;
    if ((wick - level) * direction <= .1 * atr) touch ??= i;
  }
  return touch === undefined ? {label: "Held 5 days", index: end + 5} : {label: "Retest held", index: touch};
}

export function assessPattern(bars: Bar[], p: Pattern, atr: number): Quality {
  const {end, trigger, invalidation, status} = p;
  const close = bars[end].close;
  const today = volume(bars[end]);
  const baseline = today && typicalVolume(bars, end);
  const relativeVolume = today && baseline ? today / baseline : undefined;
  const contraction = volumeContraction(bars, p);
  const shape = fit(bars, p);
  const triangle = p.kind.endsWith("triangle");
  const down = "breakSide" in p && p.breakSide === "down";
  const direction = triangle ? (status !== "Breakout" ? 0 : down ? -1 : 1) : Math.sign(trigger - invalidation);
  let aligned: boolean | undefined;
  if (direction && end >= 50) {
    let total = 0;
    for (let i = end - 50; i < end; i++) total += bars[i].close;
    aligned = (close - total / 50) * direction > 0;
  }
  const result: Quality = {grade: "Mixed", fit: shape, relativeVolume, contraction, aligned};
  if (status === "Breakout") {
    const level = triangle && down ? invalidation : trigger;
    if (atr > 0 && end >= 14) result.strength = direction * (close - level) / atr;
    const firm = result.strength != null && result.strength >= .25;
    if (shape === "Clear" && firm && relativeVolume != null && relativeVolume >= 1.5) result.grade = "Strong";
    else if (shape === "Ambiguous" || (result.strength != null && !firm)) result.grade = "Weak";
    result.followUp = followUp(bars, end, level, direction, atr);
  } else if (status === "Early") result.grade = "Early";
  else if (status === "Failed" || shape === "Ambiguous") result.grade = "Weak";
  else if (aligned && contraction != null && contraction < CONTRACTION_RATIO) result.grade = "Strong";
  return result;
}
