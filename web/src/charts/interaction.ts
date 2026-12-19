import type { KeyboardEvent, PointerEvent } from "react";

export function pointerFraction(event: PointerEvent) {
  const { left, width } = event.currentTarget.getBoundingClientRect();
  if (!width) return null;
  return Math.max(0, Math.min(1, (event.clientX - left) / width));
}

type CursorRange = { min?: number; max: number; step?: number; page?: number };

export function moveCursor(event: KeyboardEvent, value: number, { min = 0, max, step = 1, page }: CursorRange) {
  let next: number;
  switch (event.key) {
    case "Home": next = min; break;
    case "End": next = max; break;
    case "ArrowLeft": next = value - step; break;
    case "ArrowRight": next = value + step; break;
    case "ArrowDown":
    case "ArrowUp":
      // On non-slider charts the vertical arrows still scroll the page.
      if (event.currentTarget.getAttribute("role") !== "slider") return null;
      next = value + (event.key === "ArrowUp" ? step : -step);
      break;
    case "PageDown":
    case "PageUp":
      if (page == null) return null;
      next = value + (event.key === "PageUp" ? page : -page);
      break;
    default: return null;
  }
  event.preventDefault();
  return Math.max(min, Math.min(max, next));
}

// On phones the indicator list sits below the chart and the header stays pinned.
export function revealChart(chart: Element | null | undefined) {
  if (!chart) return;
  const top = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  if (chart.getBoundingClientRect().top < top) chart.scrollIntoView({ block: "start" });
}
