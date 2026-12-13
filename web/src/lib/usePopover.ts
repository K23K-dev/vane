import { useLayoutEffect, useState, type RefObject } from "react";

type ElementRef = RefObject<HTMLElement | null>;
type Sizing = { matchWidth?: boolean; maxHeight?: number };

// Panels live under document.body so cards with clipped overflow can't cut them off.
export function usePopover(anchor: ElementRef, panel: ElementRef, {matchWidth, maxHeight = Infinity}: Sizing = {}) {
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => {
    const field = anchor.current, popup = panel.current;
    if (!open || !field || !popup) return;
    const place = () => {
      const rect = field.getBoundingClientRect();
      const gap = 5, margin = 8;
      const width = document.documentElement.clientWidth;
      if (!width) return;
      if (rect.bottom <= 0 || rect.top >= window.innerHeight) {
        setOpen(false);
        return;
      }
      const below = window.innerHeight - rect.bottom - gap - margin;
      const above = rect.top - gap - margin;
      if (matchWidth) popup.style.minWidth = Math.min(rect.width, width - 2 * margin) + "px";
      const flip = below < Math.min(popup.scrollHeight + 2, maxHeight) && above > below;
      popup.style.maxHeight = Math.max(40, Math.min(flip ? above : below, maxHeight)) + "px";
      popup.style.top = (flip ? rect.top - gap - popup.offsetHeight : rect.bottom + gap) + "px";
      popup.style.left = Math.max(margin, Math.min(rect.left, width - popup.offsetWidth - margin)) + "px";
    };
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!field.contains(target) && !popup.contains(target)) setOpen(false);
    };
    const scroll = (event: Event) => {
      if (event.target !== popup) place();
    };
    place();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    observer?.observe(field);
    observer?.observe(popup);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", scroll, true);
    return () => {
      observer?.disconnect();
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", scroll, true);
    };
  }, [open, anchor, panel, matchWidth, maxHeight]);
  return [open, setOpen] as const;
}
