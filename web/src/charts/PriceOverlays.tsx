import { memo, useMemo, useState } from "react";
import { Repeat2 } from "lucide-react";
import { exponentialMovingAverage, halvingCycle, halvings, simpleMovingAverage } from "./overlaySeries";
import { money } from "../lib/format";
import { readLocalJson, saveLocal, storageKeys } from "../lib/storage";
import type { Observation } from "../lib/market";
import type { CandleChart } from "./candles";
import { candleX } from "./MarketCandles";
import "./PriceOverlays.css";

const periods = [50, 200] as const;
const defaults = { 50: true, 200: true, cycle: false, log: true };
type Settings = typeof defaults;

function preferences(key: string): Settings {
  const stored = readLocalJson(key) as Partial<Settings> | null;
  if (typeof stored?.[50] !== "boolean" || typeof stored[200] !== "boolean") return defaults;
  return {50: stored[50], 200: stored[200], cycle: stored.cycle === true, log: stored.log !== false};
}

export function useOverlaySettings(id: string) {
  const bitcoin = id === "btc";
  const key = bitcoin ? storageKeys.bitcoinOverlays :
    id === "spy" || id === "qqq" ? storageKeys.equityOverlays : null;
  const [settings, setSettings] = useState(() => key ? preferences(key) : defaults);
  const toggle = (option: keyof Settings) => {
    if (!key) return;
    const next = {...settings, [option]: !settings[option]};
    setSettings(next);
    saveLocal(key, bitcoin ? next : {50: next[50], 200: next[200]});
  };
  const cycle = bitcoin && settings.cycle;
  return { settings, toggle, bitcoin, cycle, logScale: cycle && settings.log, enabled: !!key };
}

type Overlays = ReturnType<typeof useOverlaySettings>;

export function useAverageLines(all: Observation[], visible: Observation[], {settings, bitcoin, enabled}: Overlays) {
  // Calculate on all daily closes, then sample the final session of each visible bar.
  const daily = useMemo(() => {
    if (!enabled) return;
    const average = bitcoin ? simpleMovingAverage : exponentialMovingAverage;
    return {
      indices: new Map(all.map((p, i) => [p.date, i])),
      series: periods.map(days => ({days, values: average(all, days)})),
    };
  }, [all, bitcoin, enabled]);
  return useMemo(() => daily?.series.map(({days, values}) => ({
    days, enabled: settings[days],
    values: settings[days] ? visible.map(p => {
      const index = daily.indices.get(p.date);
      if (index == null) return null;
      const value = values[index];
      if (value == null || !("startTime" in p)) return value;
      // Use this candle's price in place of the day's eventual close. Each day
      // still contributes once, even when the chart has several bars per day.
      const weight = bitcoin || values[index - 1] == null ? 1 / days : 2 / (days + 1);
      return value + (p.value - all[index].value) * weight;
    }) : [],
  })) ?? [], [all, bitcoin, daily, visible, settings]);
}

type Lines = ReturnType<typeof useAverageLines>;

export function OverlayControls({ overlays, lines, index, onCycle, symbol }: {
  overlays: Overlays; lines: Lines; index: number; onCycle: () => void; symbol: string;
}) {
  const {bitcoin} = overlays;
  return <div className="price-overlays" role="group" aria-label={(bitcoin ? "Bitcoin" : symbol.toUpperCase()) + " chart overlays"}>
    {lines.map(({days, enabled, values}) =>
      <button key={days} data-average={days} aria-pressed={enabled} type="button"
        aria-label={days + "-day " + (bitcoin ? "simple" : "exponential") + " moving average"}
        aria-description={enabled ? money(values[index]) : undefined} onClick={() => overlays.toggle(days)}>
        <i aria-hidden="true"/>{days}D {bitcoin ? "SMA" : "EMA"}
        {enabled && <b>{money(values[index])}</b>}
      </button>)}
    {bitcoin && <button type="button" className="btc-cycle-toggle" aria-pressed={overlays.cycle}
      aria-label="4-year halving cycle" onClick={onCycle}><Repeat2 size={15} aria-hidden="true"/>4Y cycle</button>}
    {overlays.cycle && <button type="button" className="btc-log-toggle" aria-pressed={overlays.logScale}
      onClick={() => overlays.toggle("log")}>Log scale</button>}
  </div>;
}

export const AveragePaths = memo(function AveragePaths({ lines, chart, points, x, y }: {
  lines: Lines; chart: CandleChart | null; points: Observation[];
  x: (point: Observation) => number; y: (value: number) => number;
}) {
  return <g aria-hidden="true">{lines.map(({days, enabled, values}) => {
    if (!enabled) return null;
    let path = "";
    let last = -2;
    values.forEach((value, index) => {
      if (value == null) return;
      const bar = chart?.bars[index];
      const slot = bar?.slot ?? index;
      const left = chart && bar ? candleX(bar, chart.slots) : x(points[index]);
      path += (slot === last + 1 ? "L" : "M") + left.toFixed(2) + "," + y(value).toFixed(2);
      last = slot;
    });
    return path && <path key={days} className="price-average" data-average={days} d={path}/>;
  })}</g>;
});

// Place each anniversary inside its actual candle, even for weekly or monthly bars.
function position(date: string, chart: CandleChart, first: string, last: string) {
  if (date <= first) return 0;
  if (date > last) return 100;
  const time = Date.parse(date);
  const bar = chart.bars.find(bar => bar.date >= date);
  if (!bar) return 100;
  const begin = Date.parse(bar.startDate);
  const width = Date.parse(bar.date) - begin + 86_400_000;
  return 100 * (bar.slot + Math.max(0, (time - begin) / width)) / chart.slots;
}

export const CycleGuide = memo(function CycleGuide({ chart, first, last }: {
  chart: CandleChart; first: string; last: string;
}) {
  const years = halvings.flatMap((start, i) => {
    const stops: string[] = [];
    const next = halvings[i + 1];
    for (let year = Number(start.slice(0, 4)); year <= Number(last.slice(0, 4)); year++) {
      const date = year + start.slice(4);
      if (date > last || (next && date >= next)) break;
      stops.push(date);
    }
    return stops;
  });
  return <div className="btc-cycle-guide" aria-hidden="true">
    {years.map((date, i) => {
      const next = years[i + 1];
      if (next && next <= first) return null;
      const left = position(date, chart, first, last);
      const right = next ? position(next, chart, first, last) : 100;
      const halving = date >= first && halvings.includes(date);
      const year = halvingCycle(date)!.year;
      return <div key={date} data-year={year} data-halving={halving ? date : undefined}
        style={{left: left + "%", width: (right - left) + "%"}}>
        <span>{halving ? <><em>20</em>{date.slice(2, 4)}<b> halving</b></> : "Y" + year}</span>
      </div>;
    })}
  </div>;
});
