import { memo, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChartArea, ChartCandlestick } from "lucide-react";
import { groupCandles, hasPrices, type Candle } from "./candles";
import { formatDate, timeEastern } from "../lib/format";
import { readLocal, saveLocal } from "../lib/storage";
import type { Observation } from "../lib/market";

const preferenceKey = "disclosed.market-chart.v1";
type Chart = { bars: Candle[]; slots: number; interval: string };

function candleLabels(dates: (string | undefined)[], limit: number, points: Observation[]) {
  const days = (Date.parse(points.at(-1)!.date) - Date.parse(points[0].date)) / 86_400_000;
  const format = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", month: days < 8 * 365 ? "short" : undefined,
    day: days < 186 ? "numeric" : undefined, year: days < 186 ? undefined : "numeric",
  });
  // Leave about 96 pixels between labels, including space for the end labels.
  const last = dates.length - 1;
  const count = Math.min(last, days > 3 * 365 ? 5 : 6, Math.floor(limit / 16));
  const ticks = [];
  for (let i = 0; i <= count; i++) {
    const slot = Math.round(i * last / count);
    const date = dates[slot];
    if (date) ticks.push({ label: format.format(Date.parse(date)), left: (slot + .5) * 100 / dates.length });
  }
  return ticks;
}

// Leave a real gap for missing bars. Daily aggregation would collapse a session to one bar.
function sessionChart(points: Observation[], width: number) {
  const start = Date.parse(points[0].date);
  const bars = points.filter(hasPrices).map(bar => ({
    ...bar, startDate: bar.date, slot: (Date.parse(bar.date) - start) / 300_000,
  }));
  const slots = bars.at(-1)!.slot + 1;
  const count = Math.min(bars.length, Math.max(2, Math.min(7, Math.floor(width / 86))));
  const labels = Array.from({length: count}, (_, i) => {
    const slot = Math.round(i * (slots - 1) / Math.max(1, count - 1));
    return {label: timeEastern(new Date(start + slot * 300_000)), left: 100 * (slot + .5) / slots};
  });
  return {bars, slots, interval: "5 min", labels, indexBySlot: new Map(bars.map((bar, i) => [bar.slot, i]))};
}

export function useCandles(points: Observation[], candlesOnly: boolean, intraday = false) {
  const plot = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  // Reserve room for each body, wick and the gap between candles.
  const limit = Math.max(32, Math.floor(width / 6));
  const [enabled, setEnabled] = useState(() => readLocal(preferenceKey) !== "area");
  const hasPlot = points.length > 1 || (intraday && points.length === 1);
  const hasPrices = hasPlot && points.at(-1)?.open != null;
  useLayoutEffect(() => {
    const el = plot.current;
    if (!el) return;
    const resize = () => {
      if (el.clientWidth) setWidth(el.clientWidth);
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    return () => observer.disconnect();
  }, [hasPlot, hasPrices]);
  const chart = useMemo(() => {
    if (!hasPrices) return null;
    if (intraday) return sessionChart(points, width);
    const { bars, interval, slotDates } = groupCandles(points, limit);
    // A close-only last period must never make an older price look current.
    if (bars.length < 2 || bars.at(-1)?.date !== points.at(-1)?.date) return null;
    const indexBySlot = new Map(bars.map((bar, i) => [bar.slot, i]));
    return { bars, interval, slots: slotDates.length, indexBySlot, labels: candleLabels(slotDates, limit, points) };
  }, [hasPrices, points, limit, intraday, width]);
  function selectMode(candles: boolean) {
    setEnabled(candles);
    saveLocal(preferenceKey, candles ? "candles" : "area");
  }
  return { plot, width, chart: candlesOnly || enabled ? chart : null, canSwitch: !candlesOnly && !!chart, selectMode };
}

export function ChartMode({ candles, onChange }: { candles: boolean; onChange: (candles: boolean) => void }) {
  return <div className="market-segment market-mode" role="group" aria-label="Chart type">
    <button type="button" aria-pressed={candles} aria-label="Candlestick chart" title="Candlestick chart"
      onClick={() => onChange(true)}><ChartCandlestick size={16} aria-hidden="true"/></button>
    <button type="button" aria-pressed={!candles} aria-label="Area chart" title="Area chart"
      onClick={() => onChange(false)}><ChartArea size={16} aria-hidden="true"/></button>
  </div>;
}

export function candleDate(bar: Candle) {
  if (bar.startDate === bar.date) return formatDate(bar.date);
  return formatDate(bar.startDate, bar.date) + " – " + formatDate(bar.date);
}

export function CandleDetails({ bar, interval }: { bar: Candle; interval: string }) {
  const prices = [["Open", bar.open], ["High", bar.high], ["Low", bar.low], ["Close", bar.value]] as const;
  return <div className="market-ohlc" role="group" aria-label="Candle prices">
    <span>{interval}</span>
    {prices.map(([name, value]) => <span key={name}>
      <abbr title={name} aria-label={name}>{name[0]}</abbr>{value.toFixed(2)}
    </span>)}
  </div>;
}

export function candleX(bar: Candle, slots: number) {
  return (bar.slot + 0.5) * 1000 / slots;
}

export const CandleMarks = memo(function CandleMarks({ chart, y }: { chart: Chart; y: (price: number) => number }) {
  const width = Math.min(32, 690 / chart.slots);
  return <g className="market-candles">{chart.bars.map(bar => {
    const x = candleX(bar, chart.slots);
    const open = y(bar.open);
    const close = y(bar.value);
    const height = Math.max(.7, Math.abs(open - close));
    const color = bar.value === bar.open ? "var(--muted)" : bar.value > bar.open ? "var(--purchase)" : "var(--sale)";
    return <g key={bar.date} color={color}>
      <line x1={x} x2={x} y1={y(bar.high)} y2={y(bar.low)} stroke="currentColor" vectorEffect="non-scaling-stroke"/>
      <rect x={x - width / 2} y={(open + close - height) / 2} width={width} height={height} fill="currentColor"/>
    </g>;
  })}</g>;
});
