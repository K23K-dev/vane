import { memo, useMemo, useState } from "react";
import { Repeat2 } from "lucide-react";
import { halvingCycle, halvings, simpleMovingAverage } from "./bitcoinSeries";
import { formatDate, money } from "../lib/format";
import type { Observation } from "../lib/market";
import type { Candle } from "./candles";
import { candleX } from "./MarketCandles";

const periods = [50, 200] as const;
const preferenceKey = "vane.bitcoin-overlays.v1";
const defaults = { 50: true, 200: true, cycle: false, log: true };
type Settings = typeof defaults;
type Chart = {bars: Candle[]; slots: number} | null;

function preferences(): Settings {
  try {
    const stored = JSON.parse(localStorage.getItem(preferenceKey) ?? "null");
    if (stored && typeof stored[50] === "boolean" && typeof stored[200] === "boolean"
        && typeof stored.cycle === "boolean") return {...stored, log: stored.log !== false};
  } catch { /* Storage is optional. */ }
  return defaults;
}

export function useBitcoinSettings(bitcoin: boolean) {
  const [settings, setSettings] = useState(() => bitcoin ? preferences() : defaults);
  const toggle = (key: keyof Settings) => {
    const next = {...settings, [key]: !settings[key]};
    setSettings(next);
    try { localStorage.setItem(preferenceKey, JSON.stringify(next)); } catch { /* Storage is optional. */ }
  };
  return { settings, toggle };
}

export function useBitcoinOverlays(all: Observation[] | undefined, visible: Observation[], chart: Chart,
  {settings, toggle}: ReturnType<typeof useBitcoinSettings>) {
  // Compute before slicing or grouping. A weekly bar reads the daily SMA at its last close.
  const daily = useMemo(() => {
    if (!all) return [];
    const indices = new Map(all.map((p, i) => [p.date, i]));
    return periods.map(days => {
      const series = simpleMovingAverage(all, days);
      return {days, at: (date: string) => series[indices.get(date) ?? -1] ?? null};
    });
  }, [all]);
  const lines = useMemo(() => daily.map(({days, at}) => ({
    days, enabled: settings[days], values: (chart?.bars ?? visible).map(p => at(p.date)),
  })), [daily, visible, chart, settings]);
  return {lines, cycle: settings.cycle, log: settings.log, toggle};
}

type Overlays = ReturnType<typeof useBitcoinOverlays>;

export function BitcoinControls({ overlays, index, date, onCycle }: {
  overlays: Overlays; index: number; date?: string; onCycle: () => void;
}) {
  const cycle = overlays.cycle && date ? halvingCycle(date) : null;
  return <div className="btc-overlays" role="group" aria-label="Bitcoin chart overlays">
    {overlays.lines.map(({days, enabled, values}) =>
      <button key={days} data-sma={days} aria-pressed={enabled} type="button"
        aria-label={days + "-day simple moving average"} onClick={() => overlays.toggle(days)}>
        <i aria-hidden="true"/>{days}D SMA
        {enabled && <b>{money(values[index])}</b>}
      </button>)}
    <button type="button" className="btc-cycle-toggle" aria-pressed={overlays.cycle}
      aria-label="4-year halving cycle" onClick={onCycle}><Repeat2 size={15} aria-hidden="true"/>4Y cycle</button>
    {overlays.cycle && <div className="btc-cycle-age">
      {cycle && <span>Year {cycle.year} · {cycle.days} {cycle.days === 1 ? "day" : "days"} since {formatDate(cycle.start)}</span>}
      <button type="button" aria-pressed={overlays.log} onClick={() => overlays.toggle("log")}>Log scale</button>
    </div>}
  </div>;
}

export const AveragePaths = memo(function AveragePaths({ lines, chart, points, x, y }: {
  lines: Overlays["lines"]; chart: Chart; points: Observation[];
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
    return path && <path key={days} className="btc-sma" data-sma={days} d={path}/>;
  })}</g>;
});

// Place each anniversary inside its actual candle, even for weekly or monthly bars.
function position(date: string, chart: Chart, first: string, last: string) {
  if (date <= first) return 0;
  if (date > last) return 100;
  const time = Date.parse(date);
  if (!chart) return .1 + 99.8 * (time - Date.parse(first)) / (Date.parse(last) - Date.parse(first));
  const bar = chart.bars.find(bar => bar.date >= date);
  if (!bar) return 100;
  const begin = Date.parse(bar.startDate);
  const width = Date.parse(bar.date) - begin + 86_400_000;
  return 100 * (bar.slot + Math.max(0, (time - begin) / width)) / chart.slots;
}

export const CycleGuide = memo(function CycleGuide({ chart, first, last }: {
  chart: Chart; first: string; last: string;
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
