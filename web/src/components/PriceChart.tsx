import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type CandlestickData,
  type HistogramData,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { InsiderEvent, PricePoint } from "../lib/api";

interface PriceChartProps {
  prices: PricePoint[];
  events: InsiderEvent[];
  currency: string;
  onInspect: (events: InsiderEvent[]) => void;
}

const PURCHASE_MARKER_COLOR = "#007A52";
const SALE_MARKER_COLOR = "#C52233";

export function buildDisclosureMarkers(
  eventsByAnchor: ReadonlyMap<string, InsiderEvent[]>,
): SeriesMarker<Time>[] {
  const markerGroups = new Map<string, InsiderEvent[]>();
  for (const [date, dateEvents] of eventsByAnchor) {
    for (const side of ["purchase", "sale"] as const) {
      const sideEvents = dateEvents.filter((event) => event.side === side);
      if (sideEvents.length) markerGroups.set(`${date}:${side}`, sideEvents);
    }
  }

  return [...markerGroups.entries()]
    .map(([key, group]) => {
      const [date, side] = key.split(":") as [string, "purchase" | "sale"];
      const purchase = side === "purchase";
      return {
        id: key,
        time: date,
        position: purchase ? "belowBar" as const : "aboveBar" as const,
        shape: purchase ? "arrowUp" as const : "arrowDown" as const,
        color: purchase ? PURCHASE_MARKER_COLOR : SALE_MARKER_COLOR,
        text: `${purchase ? "P" : "S"}${group.length > 1 ? ` ×${group.length}` : ""}`,
        size: 1.75,
      };
    })
    .sort((a, b) => String(a.time).localeCompare(String(b.time)));
}

function timeKey(time: Time): string {
  if (typeof time === "string") return time;
  if (typeof time === "number") return new Date(time * 1000).toISOString().slice(0, 10);
  return `${time.year}-${String(time.month).padStart(2, "0")}-${String(time.day).padStart(2, "0")}`;
}

export function anchorDate(markerDate: string, tradingDates: string[]): string | null {
  if (!tradingDates.length) return null;
  if (markerDate < tradingDates[0] || markerDate > tradingDates[tradingDates.length - 1]) return null;
  let low = 0;
  let high = tradingDates.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (tradingDates[middle] < markerDate) low = middle + 1;
    else high = middle;
  }
  return tradingDates[low] ?? null;
}

export default function PriceChart({ prices, events, currency, onInspect }: PriceChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const inspectRef = useRef(onInspect);
  inspectRef.current = onInspect;

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !prices.length) return;

    const chart = createChart(container, {
      width: container.clientWidth,
      height: container.clientHeight || 520,
      layout: {
        background: { type: ColorType.Solid, color: "#F4F7F9" },
        textColor: "#43515C",
        fontFamily: "'IBM Plex Sans Variable', 'Arial Nova', Arial, sans-serif",
        fontSize: 12,
        attributionLogo: true,
      },
      grid: {
        vertLines: { color: "#E7ECEF", style: LineStyle.Dotted },
        horzLines: { color: "#E0E7EB", style: LineStyle.Dotted },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2B59FF", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2B59FF" },
        horzLine: { color: "#7A8791", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#101820" },
      },
      rightPriceScale: {
        borderColor: "#CBD5DC",
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
      timeScale: {
        borderColor: "#CBD5DC",
        timeVisible: false,
        rightOffset: 8,
        barSpacing: 5,
        minBarSpacing: 0.55,
        fixLeftEdge: true,
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      localization: {
        priceFormatter: (price: number) => new Intl.NumberFormat("en-US", {
          style: "currency",
          currency,
          minimumFractionDigits: price < 10 ? 2 : 0,
          maximumFractionDigits: 2,
        }).format(price),
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#456E64",
      downColor: "#94656A",
      borderVisible: false,
      wickUpColor: "#36584F",
      wickDownColor: "#744A50",
      priceLineColor: "#2B59FF",
      lastValueVisible: true,
    });
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.84, bottom: 0 },
      borderVisible: false,
    });

    const candleData: CandlestickData<Time>[] = prices.map((price) => ({
      time: price.date,
      open: price.open,
      high: price.high,
      low: price.low,
      close: price.close,
    }));
    const volumeData: HistogramData<Time>[] = prices.map((price) => ({
      time: price.date,
      value: price.volume,
      color: price.close >= price.open ? "rgba(69, 110, 100, 0.22)" : "rgba(148, 101, 106, 0.20)",
    }));
    candleSeries.setData(candleData);
    volumeSeries.setData(volumeData);

    const tradingDates = prices.map((price) => price.date);
    const eventsByAnchor = new Map<string, InsiderEvent[]>();
    for (const event of events) {
      const anchor = anchorDate(event.markerDate, tradingDates);
      if (!anchor) continue;
      const group = eventsByAnchor.get(anchor) ?? [];
      group.push(event);
      eventsByAnchor.set(anchor, group);
    }

    const markers = buildDisclosureMarkers(eventsByAnchor);
    createSeriesMarkers(candleSeries, markers, { zOrder: "top" });

    let lastHoverDate = "";
    chart.subscribeCrosshairMove((parameter) => {
      if (!parameter.time) return;
      const date = timeKey(parameter.time);
      if (date === lastHoverDate) return;
      const group = eventsByAnchor.get(date);
      if (group?.length) {
        lastHoverDate = date;
        inspectRef.current(group);
      }
    });
    chart.subscribeClick((parameter) => {
      if (!parameter.time) return;
      const group = eventsByAnchor.get(timeKey(parameter.time));
      if (group?.length) inspectRef.current(group);
    });

    chart.timeScale().fitContent();

    const resizeObserver = new ResizeObserver((entries) => {
      const bounds = entries[0]?.contentRect;
      if (bounds?.width && bounds.height) chart.resize(bounds.width, bounds.height);
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
    };
  }, [prices, events, currency]);

  return <div className="price-chart" ref={containerRef} aria-label="Adjusted daily price and insider disclosures chart" />;
}
