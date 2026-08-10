import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineStyle,
  createChart,
  type CandlestickData,
  type HistogramData,
  type IChartApi,
  type ISeriesApi,
  type MouseEventParams,
  type Time,
} from "lightweight-charts";
import type { InsiderEvent, PricePoint } from "../lib/api";
import { groupDisclosureEvents } from "../lib/disclosures";
import "./PriceChart.css";

interface PriceChartProps {
  prices: PricePoint[];
  events: InsiderEvent[];
  currency: string;
  onInspect: (events: InsiderEvent[]) => void;
  focusDate?: string;
  focusRequestId?: number;
  selectedEventIds?: string[];
}

const PURCHASE_MARKER_COLOR = "#007A52";
const SALE_MARKER_COLOR = "#C52233";

export interface DisclosureOverlayMarker {
  id: string;
  time: string;
  side: InsiderEvent["side"];
  label: "P" | "S";
  count: number;
  countLabel: string | null;
  eventIds: string[];
  fillColor: string;
  selected: boolean;
}

interface PositionedDisclosureMarker extends DisclosureOverlayMarker {
  x: number;
  y: number;
  badgePlacement: "left" | "right";
}

export function buildDisclosureOverlayMarkers(
  eventsByAnchor: ReadonlyMap<string, InsiderEvent[]>,
  selectedEventIds: ReadonlySet<string> = new Set(),
): DisclosureOverlayMarker[] {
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
      const selected = group.some((event) => selectedEventIds.has(event.id));
      const insiderCount = groupDisclosureEvents(group).length;
      return {
        id: key,
        time: date,
        side,
        label: purchase ? "P" as const : "S" as const,
        count: insiderCount,
        countLabel: insiderCount > 1 ? `\u00d7${insiderCount}` : null,
        eventIds: group.map((event) => event.id),
        fillColor: purchase ? PURCHASE_MARKER_COLOR : SALE_MARKER_COLOR,
        selected,
      };
    })
    .sort((a, b) => a.time.localeCompare(b.time) || a.side.localeCompare(b.side));
}

/** @deprecated Prefer buildDisclosureOverlayMarkers for the DOM overlay model. */
export const buildDisclosureMarkers = buildDisclosureOverlayMarkers;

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

export function buildChartA11ySummary(
  prices: PricePoint[],
  events: InsiderEvent[],
  currency: string,
): string {
  if (!prices.length) {
    return "No adjusted daily price history is available for this view.";
  }

  const first = prices[0];
  const last = prices[prices.length - 1];
  const tradingDates = prices.map((price) => price.date);
  const chartableEventCount = events.filter((event) => anchorDate(event.markerDate, tradingDates) !== null).length;
  const formatter = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const eventLabel = chartableEventCount === 1 ? "insider transaction" : "insider transactions";

  return `Adjusted daily price from ${first.date} to ${last.date}, from ${formatter.format(first.close)} to ${formatter.format(last.close)}. ${chartableEventCount} chartable ${eventLabel}.`;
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
  selectedEventIds = [],
}: PriceChartProps) {
  const surfaceRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const eventsByAnchorRef = useRef<ReadonlyMap<string, InsiderEvent[]>>(new Map());
  const markerEventsRef = useRef<ReadonlyMap<string, InsiderEvent[]>>(new Map());
  const overlayMarkersRef = useRef<DisclosureOverlayMarker[]>([]);
  const pricesByDateRef = useRef<ReadonlyMap<string, PricePoint>>(new Map());
  const tradingDatesRef = useRef<string[]>([]);
  const lastHoverDateRef = useRef("");
  const layoutFrameRef = useRef<number | null>(null);
  const inspectRef = useRef(onInspect);
  const [positionedMarkers, setPositionedMarkers] = useState<PositionedDisclosureMarker[]>([]);
  const chartTitleId = useId();
  const chartSummaryId = useId();
  inspectRef.current = onInspect;

  const layoutOverlayMarkers = useCallback(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const surface = surfaceRef.current;
    if (!chart || !candleSeries || !surface) return;

    const width = surface.clientWidth;
    const height = surface.clientHeight;
    if (!width || !height) return;

    const positioned: PositionedDisclosureMarker[] = [];
    for (const marker of overlayMarkersRef.current) {
      const price = pricesByDateRef.current.get(marker.time);
      if (!price) continue;

      const x = chart.timeScale().timeToCoordinate(marker.time as Time);
      const priceCoordinate = candleSeries.priceToCoordinate(
        marker.side === "purchase" ? price.low : price.high,
      );
      if (x === null || priceCoordinate === null) continue;

      // Keep the halo and count badge inside the plotted pane. Off-screen times
      // are omitted instead of being clamped to a misleading edge position.
      if (x < 24 || x > width - 62) continue;
      const markerOffset = marker.side === "purchase" ? 25 : -25;
      const y = Math.max(26, Math.min(height - 48, priceCoordinate + markerOffset));

      positioned.push({
        ...marker,
        x,
        y,
        badgePlacement: x > width - 118 ? "left" : "right",
      });
    }
    setPositionedMarkers(positioned);
  }, []);

  const scheduleOverlayLayout = useCallback(() => {
    if (layoutFrameRef.current !== null) return;
    layoutFrameRef.current = window.requestAnimationFrame(() => {
      layoutFrameRef.current = null;
      layoutOverlayMarkers();
    });
  }, [layoutOverlayMarkers]);

  useEffect(() => {
    const surface = surfaceRef.current;
    if (!surface) return;

    const chart = createChart(surface, {
      width: surface.clientWidth,
      height: surface.clientHeight || 520,
      layout: {
        background: { type: ColorType.Solid, color: "#FFFFFF" },
        textColor: "#43515C",
        fontFamily: "'IBM Plex Sans Variable', 'Arial Nova', Arial, sans-serif",
        fontSize: 13,
        attributionLogo: true,
      },
      grid: {
        vertLines: { color: "#E8EBF0", style: LineStyle.Dotted },
        horzLines: { color: "#E1E5EB", style: LineStyle.Dotted },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2457FF", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#2457FF" },
        horzLine: { color: "#687386", width: 1, style: LineStyle.Dashed, labelBackgroundColor: "#0B1020" },
      },
      rightPriceScale: {
        borderColor: "#D5DAE2",
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
      timeScale: {
        borderColor: "#D5DAE2",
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
      upColor: "#466A61",
      downColor: "#8C626B",
      borderVisible: false,
      wickUpColor: "#34544D",
      wickDownColor: "#714952",
      priceLineColor: "#2457FF",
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

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;

    const handleCrosshairMove = (parameter: MouseEventParams<Time>) => {
      scheduleOverlayLayout();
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
    chart.timeScale().subscribeVisibleLogicalRangeChange(scheduleOverlayLayout);

    const resizeObserver = new ResizeObserver((entries) => {
      const bounds = entries[0]?.contentRect;
      if (bounds?.width && bounds.height) {
        chart.resize(bounds.width, bounds.height);
        scheduleOverlayLayout();
      }
    });
    resizeObserver.observe(surface);

    // Horizontal zoom/pan emits a visible-range change. Pointer and wheel
    // listeners also cover vertical price-scale gestures.
    surface.addEventListener("pointermove", scheduleOverlayLayout, { passive: true });
    surface.addEventListener("pointerup", scheduleOverlayLayout, { passive: true });
    surface.addEventListener("touchmove", scheduleOverlayLayout, { passive: true });
    surface.addEventListener("wheel", scheduleOverlayLayout, { passive: true });

    return () => {
      if (layoutFrameRef.current !== null) {
        window.cancelAnimationFrame(layoutFrameRef.current);
        layoutFrameRef.current = null;
      }
      resizeObserver.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshairMove);
      chart.unsubscribeClick(handleClick);
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(scheduleOverlayLayout);
      surface.removeEventListener("pointermove", scheduleOverlayLayout);
      surface.removeEventListener("pointerup", scheduleOverlayLayout);
      surface.removeEventListener("touchmove", scheduleOverlayLayout);
      surface.removeEventListener("wheel", scheduleOverlayLayout);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, [scheduleOverlayLayout]);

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
      color: price.close >= price.open ? "rgba(0, 153, 102, 0.46)" : "rgba(221, 54, 72, 0.42)",
    }));
    candleSeries.setData(candleData);
    volumeSeries.setData(volumeData);
    tradingDatesRef.current = prices.map((price) => price.date);
    pricesByDateRef.current = new Map(prices.map((price) => [price.date, price]));
    if (prices.length) chart.timeScale().fitContent();
    scheduleOverlayLayout();
  }, [prices, scheduleOverlayLayout]);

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
    const overlayMarkers = buildDisclosureOverlayMarkers(eventsByAnchor, new Set(selectedEventIds));
    overlayMarkersRef.current = overlayMarkers;
    markerEventsRef.current = new Map(overlayMarkers.map((marker) => [
      marker.id,
      (eventsByAnchor.get(marker.time) ?? []).filter((event) => event.side === marker.side),
    ]));
    scheduleOverlayLayout();
  }, [prices, events, selectedEventIds, scheduleOverlayLayout]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !focusDate) return;

    const range = focusLogicalRange(focusDate, tradingDatesRef.current);
    if (!range) return;

    chart.timeScale().setVisibleLogicalRange(range);
    scheduleOverlayLayout();
  }, [focusDate, focusRequestId, prices, scheduleOverlayLayout]);

  const inspectMarker = (markerId: string) => {
    const group = markerEventsRef.current.get(markerId);
    if (group?.length) inspectRef.current(group);
  };

  const summary = buildChartA11ySummary(prices, events, currency);

  return (
    <figure
      className="price-chart"
      aria-labelledby={chartTitleId}
      aria-describedby={chartSummaryId}
    >
      <figcaption className="price-chart__sr-only" id={chartTitleId}>
        Adjusted daily price and insider disclosures chart
      </figcaption>
      <p className="price-chart__sr-only" id={chartSummaryId}>{summary}</p>
      <div className="price-chart__surface" ref={surfaceRef} aria-hidden="true" />
      <div className="price-chart__overlay" aria-hidden="true">
        {positionedMarkers.map((marker) => (
          <span
            className={`price-chart__marker price-chart__marker--${marker.side}${marker.selected ? " is-selected" : ""}`}
            data-marker-id={marker.id}
            data-selected={marker.selected ? "true" : "false"}
            key={marker.id}
            onClick={(event) => {
              event.stopPropagation();
              inspectMarker(marker.id);
            }}
            onMouseEnter={() => inspectMarker(marker.id)}
            onPointerDown={(event) => event.stopPropagation()}
            style={{
              "--marker-fill": marker.fillColor,
              "--marker-x": `${marker.x}px`,
              "--marker-y": `${marker.y}px`,
            } as React.CSSProperties}
          >
            <span className="price-chart__marker-letter">{marker.label}</span>
            {marker.countLabel ? (
              <span className={`price-chart__marker-count price-chart__marker-count--${marker.badgePlacement}`}>
                {marker.countLabel}
              </span>
            ) : null}
          </span>
        ))}
      </div>
    </figure>
  );
}
