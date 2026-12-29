import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";
import { usePopover } from "../lib/usePopover";
import "./Dropdown.css";

type Option<T> = { value: T; label: string; disabled?: boolean; detail?: ReactNode };

export default function Dropdown<T extends string>({ label, value, options, onChange, inline, hideLabel }: {
  label: string; value: T; options: Option<T>[]; onChange: (value: T) => void; inline?: boolean; hideLabel?: boolean;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const search = useRef({ prefix: "", time: 0 });
  const [open, setOpen] = usePopover(trigger, list, { matchWidth: true, maxHeight: 290 });
  const [active, setActive] = useState(-1);
  const selected = options.findIndex(option => option.value === value);
  const choice = options[selected];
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
    const row = list.current?.children[active] as HTMLElement | undefined;
    if (!open || !list.current || !row) return;
    const panel = list.current;
    if (row.offsetTop < panel.scrollTop) panel.scrollTop = row.offsetTop;
    else if (row.offsetTop + row.offsetHeight > panel.scrollTop + panel.clientHeight) {
      panel.scrollTop = row.offsetTop + row.offsetHeight - panel.clientHeight;
    }
  }, [open, active]);

  function onKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Tab" || event.key === "Escape") {
      if (open && event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
      }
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
  return <div className={"dropdown" + (inline ? " dropdown-inline" : "")}>
    <label id={id + "-label"} htmlFor={id} className={hideLabel ? "sr-only" : undefined}>{label}</label>
    <button className="dropdown-trigger" type="button" id={id} ref={trigger} role="combobox" aria-haspopup="listbox" aria-expanded={open}
      aria-labelledby={id + "-label"} aria-controls={open ? id + "-list" : undefined}
      aria-describedby={choice?.detail ? id + "-detail" : undefined}
      aria-activedescendant={open && active >= 0 ? id + "-opt-" + active : undefined} disabled={!enabled.length}
      onClick={() => open ? setOpen(false) : show()} onKeyDown={onKey}>
      <span>{choice?.label ?? "Unavailable"}</span>
      {choice?.detail && <span id={id + "-detail"} className="dropdown-detail">{choice.detail}</span>}
      <ChevronDown size={14} aria-hidden="true"/>
    </button>
    {open && createPortal(<div ref={list} role="listbox" id={id + "-list"} aria-labelledby={id + "-label"}
      className="popover dropdown-list">
      {options.map((option, index) => <div key={option.value} role="option" id={id + "-opt-" + index}
        aria-label={option.detail ? option.label : undefined}
        aria-describedby={option.detail ? id + "-desc-" + index : undefined}
        aria-selected={index === selected} aria-disabled={option.disabled || undefined} data-active={index === active}
        onMouseMove={() => { if (!option.disabled && index !== active) setActive(index); }}
        onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
        <span>{option.label}</span>
        {option.detail && <span id={id + "-desc-" + index} className="dropdown-detail">{option.detail}</span>}
        {index === selected && <Check size={14} aria-hidden="true"/>}
      </div>)}
    </div>, document.body)}
  </div>;
}
