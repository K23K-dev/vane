import { memo, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChartArea, ChartCandlestick } from "lucide-react";
import { groupCandles, hasPrices, intradayIntervalMs, marketCandleLimit, type Candle, type CandleChart } from "./candles";
import { monthCandles, useMonthBars } from "./monthBars";
import type { Intraday } from "../features/market/useIntraday";
import { formatDate, shortDate, shortMonth, timeEastern, yearOnly } from "../lib/format";
import { readLocal, saveLocal, storageKeys } from "../lib/storage";
import { candlePrice, type Observation } from "../lib/market";

function candleLabels(dates: (string | undefined)[], width: number, points: Observation[]) {
  const days = (Date.parse(points.at(-1)!.date) - Date.parse(points[0].date)) / 86_400_000;
  const format = days < 186 ? shortDate : days < 8 * 365 ? shortMonth : yearOnly;
  // Leave about 96 pixels between labels, including space for the end labels.
  const last = dates.length - 1;
  const count = Math.min(last, days > 3 * 365 ? 5 : 6, Math.max(1, Math.floor(width / 96)));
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
  const bars: Candle[] = points.filter(hasPrices).map(bar => ({
    ...bar, startDate: bar.date, slot: (Date.parse(bar.date) - start) / intradayIntervalMs,
  }));
  const slots = bars.at(-1)!.slot + 1;
  const count = Math.min(bars.length, Math.max(2, Math.min(7, Math.floor(width / 86))));
  const labels = Array.from({length: count}, (_, i) => {
    const slot = Math.round(i * (slots - 1) / Math.max(1, count - 1));
    return {label: timeEastern(new Date(start + slot * intradayIntervalMs)), left: 100 * (slot + .5) / slots};
  });
  return {bars, slots, interval: "5 min", labels, indexBySlot: new Map(bars.map((bar, i) => [bar.slot, i]))};
}

export function useCandles(points: Observation[], mode: "auto" | "bitcoin" | "intraday",
  monthSymbol?: string, session?: Intraday) {
  const intraday = mode === "intraday";
  const plot = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const limit = marketCandleLimit(width);
  const [enabled, setEnabled] = useState(() => readLocal(storageKeys.chartType) !== "area");
  const hasPlot = points.length > 1 || (intraday && points.length === 1);
  const hasOhlc = hasPlot && points.at(-1)?.open != null;
  const bitcoin = mode === "bitcoin";
  const monthBars = useMonthBars(!intraday && hasOhlc && (bitcoin || enabled) ? monthSymbol : undefined);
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
  }, [hasPlot, hasOhlc]);
  const chart = useMemo(() => {
    if (!hasOhlc) return null;
    if (intraday) return sessionChart(points, width);
    const detailed = monthBars && monthCandles(points, monthBars, bitcoin, limit, session);
    const { bars, interval, slotDates } = detailed ?? groupCandles(points, limit, bitcoin ? "bitcoin" : "stocks");
    // A close-only last period must never make an older price look current.
    if (bars.length < 2 || bars.at(-1)?.date !== points.at(-1)?.date) return null;
    const indexBySlot = new Map(bars.map((bar, i) => [bar.slot, i]));
    return { bars, interval, slots: slotDates.length, indexBySlot, labels: candleLabels(slotDates, width, points) };
  }, [hasOhlc, points, limit, intraday, width, monthBars, bitcoin, session]);
  function selectMode(candles: boolean) {
    setEnabled(candles);
    saveLocal(storageKeys.chartType, candles ? "candles" : "area");
  }
  return { plot, width, chart: mode !== "auto" || enabled ? chart : null, canSwitch: mode === "auto" && !!chart, selectMode };
}

export function ChartMode({ candles, onChange }: { candles: boolean; onChange: (candles: boolean) => void }) {
  return <div className="market-segment market-mode" role="group" aria-label="Chart type">
    <button type="button" aria-pressed={candles} aria-label="Candlestick chart" title="Candlestick chart"
      onClick={() => onChange(true)}><ChartCandlestick size={16} aria-hidden="true"/></button>
    <button type="button" aria-pressed={!candles} aria-label="Area chart" title="Area chart"
      onClick={() => onChange(false)}><ChartArea size={16} aria-hidden="true"/></button>
  </div>;
}

export function candleDate(bar: Pick<Candle, "startDate" | "date">) {
  if (bar.startDate === bar.date) return formatDate(bar.date);
  return formatDate(bar.startDate, bar.date) + " – " + formatDate(bar.date);
}

export function CandleDetails({ bar }: { bar: Candle }) {
  const prices = [["Open", bar.open], ["High", bar.high], ["Low", bar.low], ["Close", bar.value]] as const;
  return <div className="market-ohlc" role="group" aria-label="Candle prices">
    {prices.map(([name, value]) => <span key={name}>
      <abbr title={name} aria-label={name}>{name[0]}</abbr>{candlePrice(value)}
    </span>)}
  </div>;
}

export function candleX(bar: Candle, slots: number) {
  return (bar.slot + 0.5) * 1000 / slots;
}

export const CandleMarks = memo(function CandleMarks({ chart, y, plotWidth }: {
  chart: CandleChart; y: (price: number) => number; plotWidth?: number;
}) {
  // The SVG is 1000 units wide. Limit sparse daily fallback candles to 11 CSS pixels.
  const width = Math.min(plotWidth ? 11000 / plotWidth : 32, 690 / chart.slots);
  return <g className="market-candles">{chart.bars.map(bar => {
    const x = candleX(bar, chart.slots);
    const close = y(bar.value);
    // A round cap keeps the single closing point circular on a stretched chart.
    if (bar.closing_print) return <line key={bar.date} x1={x} x2={x} y1={close} y2={close}
      stroke="var(--chart-color)" strokeLinecap="round" strokeWidth={5} vectorEffect="non-scaling-stroke"/>;
    const open = y(bar.open);
    const height = Math.max(.7, Math.abs(open - close));
    const color = bar.value === bar.open ? "var(--muted)" : bar.value > bar.open ? "var(--purchase)" : "var(--sale)";
    return <g key={bar.slot} color={color}>
      <line x1={x} x2={x} y1={y(bar.high)} y2={y(bar.low)} stroke="currentColor" vectorEffect="non-scaling-stroke"/>
      <rect x={x - width / 2} y={(open + close - height) / 2} width={width} height={height} fill="currentColor"/>
    </g>;
  })}</g>;
});
