import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

// A fixed, non-modal menu. Follow its trigger as toolbar chips wrap.
export function Flyout({anchor, close, children, label, className = ""}: {
  anchor: HTMLElement; close: () => void; children: ReactNode; label: string; className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const onClose = useRef(close);
  useLayoutEffect(() => { onClose.current = close; });
  useLayoutEffect(() => {
    const el = ref.current!;
    function place() {
      const rect = anchor.getBoundingClientRect();
      const height = window.innerHeight;
      const below = height - rect.bottom - 14;
      const above = rect.top - 14;
      const up = below < 310 && above > below;
      el.style.maxHeight = Math.max(175, up ? above : below) + "px";
      el.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - el.offsetWidth - 16)) + "px";
      el.style.top = Math.max(6, Math.min(height - el.offsetHeight - 8, up ? rect.top - el.offsetHeight - 4 : rect.bottom + 3)) + "px";
    }
    function outside(e: Event) {
      if (!(e.target instanceof Node) || el.contains(e.target) || anchor.contains(e.target)) return;
      // Dropdown mounts its list under document.body to escape the flyout's clipped overflow.
      const list = el.querySelector('[role="combobox"][aria-expanded="true"]')?.getAttribute("aria-controls");
      if (list && document.getElementById(list)?.contains(e.target)) return;
      onClose.current();
    }
    function key(e: KeyboardEvent) {
      if (e.defaultPrevented) return;
      if (e.key === "Escape") {
        e.preventDefault();
        onClose.current();
        anchor.focus({preventScroll: true});
        return;
      }
      if (!["ArrowDown","ArrowUp"].includes(e.key) || !(e.target instanceof HTMLElement)
        || e.target.matches('[role="combobox"],textarea,input:not([type=search])')) return;
      const buttons = Array.from(el.querySelectorAll<HTMLButtonElement>("button:not(:disabled):not(.fly-back)"));
      if (!buttons.length) return;
      e.preventDefault();
      const current = buttons.findIndex(b => b === e.target);
      const i = current < 0 ? (e.key === "ArrowUp" ? buttons.length - 1 : 0)
        : (current + (e.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length;
      buttons[i].focus();
    }
    place();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    observer?.observe(el);
    el.querySelector<HTMLElement>("input:not([type=hidden]),select,button")?.focus({preventScroll:true});
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", key);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", key);
    };
  }, [anchor]);
  return <div ref={ref} className={"flyout " + className} role="dialog" aria-label={label}>{children}</div>;
}

export function Menu({label, trigger, children, className = "", title}: {
  label: string; trigger: ReactNode; children: (close: () => void) => ReactNode; className?: string; title?: string;
}) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const close = () => setAnchor(null);
  return <>
    <button type="button" aria-label={label} title={title ?? label} className={className}
      onClick={e => setAnchor(anchor ? null : e.currentTarget)} aria-expanded={!!anchor} aria-haspopup="dialog">{trigger}</button>
    {anchor && <Flyout anchor={anchor} close={close} label={label} className="choice-menu">{children(close)}</Flyout>}
  </>;
}
