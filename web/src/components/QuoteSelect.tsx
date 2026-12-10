import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

type Option = { value: string; label: string; disabled?: boolean };

export default function QuoteSelect({ label, value, options, onChange, inline = false }: {
  label: string; value: string; options: Option[]; onChange: (value: string) => void; inline?: boolean;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const search = useRef({ prefix: "", time: 0 });
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [position, setPosition] = useState({ top: 0, left: 0, width: 0, maxHeight: 300 });
  const selected = options.findIndex(option => option.value === value);
  const enabled = options.map((option, index) => option.disabled ? -1 : index).filter(index => index >= 0);

  function show(index = enabled.includes(selected) ? selected : enabled[0]) {
    if (index === undefined) return;
    setActive(index);
    setOpen(true);
  }
  function choose(index: number) {
    if (!options[index] || options[index].disabled) return;
    setOpen(false);
    if (options[index].value !== value) onChange(options[index].value);
  }
  useLayoutEffect(() => {
    if (!open) return;
    function place() {
      const rect = trigger.current?.getBoundingClientRect();
      if (!rect) return;
      const gap = 5, margin = 8;
      const below = window.innerHeight - rect.bottom - gap - margin;
      const above = rect.top - gap - margin;
      const desired = Math.min(290, options.length * 37 + 12);
      const flip = below < desired && above > below;
      const maxHeight = Math.max(34, Math.min(desired, flip ? above : below));
      const width = Math.min(window.innerWidth - 2 * margin, Math.max(rect.width, inline ? 134 : 188));
      setPosition({ width, maxHeight, top: flip ? rect.top - gap - maxHeight : rect.bottom + gap,
        left: Math.max(margin, Math.min(rect.left, window.innerWidth - width - margin)) });
    }
    function outside(event: Event) {
      const target = event.target as Node;
      if (!trigger.current?.contains(target) && !list.current?.contains(target)) setOpen(false);
    }
    function scrolled(event: Event) {
      if (event.target !== list.current) place();
    }
    place();
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", scrolled, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", scrolled, true);
    };
  }, [open, options.length, inline]);

  useLayoutEffect(() => {
    const row = list.current?.children[active] as HTMLElement | undefined;
    if (!open || !list.current || !row) return;
    const panel = list.current;
    if (row.offsetTop < panel.scrollTop) panel.scrollTop = row.offsetTop;
    else if (row.offsetTop + row.offsetHeight > panel.scrollTop + panel.clientHeight) {
      panel.scrollTop = row.offsetTop + row.offsetHeight - panel.clientHeight;
    }
  }, [open, active, position.maxHeight]);

  function onKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Tab" || event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey || !enabled.length) return;
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      if (open) choose(active); else show();
      return;
    }
    if (["Home", "End", "ArrowDown", "ArrowUp", "PageDown", "PageUp"].includes(event.key)) {
      event.preventDefault();
      if (event.key === "Home") show(enabled[0]);
      else if (event.key === "End") show(enabled.at(-1));
      else if (!open) show();
      else {
        const step = event.key.startsWith("Page") ? 7 : 1;
        const direction = event.key.endsWith("Down") ? step : -step;
        show(enabled[Math.max(0, Math.min(enabled.length - 1, enabled.indexOf(active) + direction))]);
      }
      return;
    }
    if (event.key.length !== 1) return;
    const letter = event.key.toLowerCase();
    const now = Date.now();
    const prefix = now - search.current.time < 700 && search.current.prefix !== letter ? search.current.prefix + letter : letter;
    search.current = { prefix, time: now };
    const start = prefix.length === 1 ? (open ? active : selected) + 1 : (open ? active : selected);
    for (let i = 0; i < options.length; i++) {
      const index = (Math.max(0, start) + i) % options.length;
      const option = options[index];
      if (!option.disabled && (option.label.toLowerCase().startsWith(prefix) || option.value.toLowerCase().startsWith(prefix))) {
        event.preventDefault();
        show(index);
        break;
      }
    }
  }
  return <div className={"pm-picker" + (inline ? " pm-picker-inline" : "")}>
    <label id={id + "-label"} htmlFor={id}>{label}</label>
    <button type="button" id={id} ref={trigger} role="combobox" aria-haspopup="listbox" aria-expanded={open}
      aria-labelledby={id + "-label"} aria-controls={open ? id + "-list" : undefined}
      aria-activedescendant={open && active >= 0 ? id + "-opt-" + active : undefined} disabled={!enabled.length}
      onClick={() => open ? setOpen(false) : show()} onKeyDown={onKey}>
      <span>{options[selected]?.label ?? "Unavailable"}</span><ChevronDown size={14} aria-hidden="true"/>
    </button>
    {open && createPortal(<div ref={list} role="listbox" id={id + "-list"} aria-labelledby={id + "-label"}
      className="pm-picker-list" style={position}>
      {options.map((option, index) => <div key={option.value} role="option" id={id + "-opt-" + index}
        aria-selected={index === selected} aria-disabled={option.disabled || undefined} data-active={index === active}
        onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
        <span>{option.label}</span>{index === selected && <Check size={14} aria-hidden="true"/>}
      </div>)}
    </div>, document.body)}
  </div>;
}
