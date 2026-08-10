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
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { InsiderEvent, PricePoint } from "../lib/api";

interface PriceChartProps {
  prices: PricePoint[];
  events: InsiderEvent[];
  currency: string;
  onInspect: (events: InsiderEvent[]) => void;
  focusDate?: string;
  focusRequestId?: number;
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
        text: `${purchase ? "P" : "S"}${group.length > 1 ? ` \u00d7${group.length}` : ""}`,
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

export interface LogicalFocusRange {
  from: number;
  to: number;
}

export function focusLogicalRange(
  markerDate: string,
  tradingDates: string[],
  windowSessions = 120,
): LogicalFocusRange | null {
  const anchor = anchorDate(markerDate, tradingDates);
  if (!anchor) return null;

  const anchorIndex = tradingDates.indexOf(anchor);
  if (anchorIndex < 0) return null;

  const sessionCount = Math.min(
    tradingDates.length,
    Math.max(1, Math.floor(windowSessions)),
  );
  const preferredStart = anchorIndex - Math.floor(sessionCount / 2);
  const from = Math.max(
    0,
    Math.min(preferredStart, tradingDates.length - sessionCount),
  );

  return { from, to: from + sessionCount - 1 };
}

export default function PriceChart({
  prices,
  events,
  currency,
  onInspect,
  focusDate,
  focusRequestId,
}: PriceChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const eventsByAnchorRef = useRef<ReadonlyMap<string, InsiderEvent[]>>(new Map());
  const tradingDatesRef = useRef<string[]>([]);
  const lastHoverDateRef = useRef("");
  const inspectRef = useRef(onInspect);
  inspectRef.current = onInspect;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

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
        minBarSpacing: 0.02,
        fixLeftEdge: true,
        lockVisibleTimeRangeOnResize: true,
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

    const markers = createSeriesMarkers(candleSeries, [], { zOrder: "top" });
    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;
    markersRef.current = markers;

    const handleCrosshairMove = (parameter: MouseEventParams<Time>) => {
      if (!parameter.time) {
        lastHoverDateRef.current = "";
        return;
      }
      const date = timeKey(parameter.time);
      const group = eventsByAnchorRef.current.get(date);
      if (!group?.length) {
        lastHoverDateRef.current = "";
        return;
      }
      if (date === lastHoverDateRef.current) return;
      lastHoverDateRef.current = date;
      inspectRef.current(group);
    };
    const handleClick = (parameter: MouseEventParams<Time>) => {
      if (!parameter.time) return;
      const group = eventsByAnchorRef.current.get(timeKey(parameter.time));
      if (group?.length) inspectRef.current(group);
    };
    chart.subscribeCrosshairMove(handleCrosshairMove);
    chart.subscribeClick(handleClick);

    const resizeObserver = new ResizeObserver((entries) => {
      const bounds = entries[0]?.contentRect;
      if (bounds?.width && bounds.height) chart.resize(bounds.width, bounds.height);
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshairMove);
      chart.unsubscribeClick(handleClick);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      markersRef.current = null;
    };
  }, []);

  useEffect(() => {
    chartRef.current?.applyOptions({
      localization: {
        priceFormatter: (price: number) => new Intl.NumberFormat("en-US", {
          style: "currency",
          currency,
          minimumFractionDigits: price < 10 ? 2 : 0,
          maximumFractionDigits: 2,
        }).format(price),
      },
    });
  }, [currency]);

  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    if (!chart || !candleSeries || !volumeSeries) return;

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
    tradingDatesRef.current = prices.map((price) => price.date);
    if (prices.length) chart.timeScale().fitContent();
  }, [prices]);

  useEffect(() => {
    const tradingDates = tradingDatesRef.current;
    const eventsByAnchor = new Map<string, InsiderEvent[]>();
    for (const event of events) {
      const anchor = anchorDate(event.markerDate, tradingDates);
      if (!anchor) continue;
      const group = eventsByAnchor.get(anchor) ?? [];
      group.push(event);
      eventsByAnchor.set(anchor, group);
    }
    eventsByAnchorRef.current = eventsByAnchor;
    lastHoverDateRef.current = "";
    markersRef.current?.setMarkers(buildDisclosureMarkers(eventsByAnchor));
  }, [prices, events]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !focusDate) return;

    const range = focusLogicalRange(focusDate, tradingDatesRef.current);
    if (!range) return;

    chart.timeScale().setVisibleLogicalRange(range);
  }, [focusDate, focusRequestId, prices]);

  return (
    <div className="price-chart" ref={containerRef} aria-label="Adjusted daily price and insider disclosures chart" />
  );
}
