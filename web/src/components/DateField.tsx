import { useId, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { CalendarDays } from "lucide-react";
import { validDate } from "../lib/format";
import { usePopover } from "../lib/usePopover";
import CalendarGrid from "./CalendarGrid";
import "./DateField.css";

type Props = { label: string; value: string; min: string; max: string; onChange: (date: string) => void };

function displayDate(value: string) {
  return value ? value.slice(5, 7) + "/" + value.slice(8) + "/" + value.slice(0, 4) : "";
}

function parseDate(text: string) {
  const parts = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text) ?? /^(\d{2})(\d{2})(\d{4})$/.exec(text);
  const date = parts ? parts[3] + "-" + parts[1].padStart(2, "0") + "-" + parts[2].padStart(2, "0") : text;
  return validDate(date) ? date : "";
}

export default function DateField({ label, value, min, max, onChange }: Props) {
  const id = useId();
  const field = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = usePopover(field, panel);
  const [typed, setTyped] = useState<string | null>(null);
  const editing = typed !== null && (!value || parseDate(typed) === value);
  const display = value === min ? "First available" : displayDate(value);
  function choose(date: string) {
    setTyped(null);
    setOpen(false);
    onChange(date);
    trigger.current?.focus({preventScroll: true});
  }
  function handleKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
      trigger.current?.focus({preventScroll: true});
    }
    if (event.key === "Tab") {
      const buttons = event.currentTarget.querySelectorAll<HTMLButtonElement>("button:enabled:not([tabindex='-1'])");
      if (event.target === buttons[event.shiftKey ? 0 : buttons.length - 1]) {
        setOpen(false);
        trigger.current?.focus({preventScroll: true});
      }
    }
  }
  return <div className="date-field">
    <label htmlFor={id}>{label}</label>
    <span ref={field}>
      <input id={id} type="text" autoComplete="off" inputMode="numeric" placeholder="MM/DD/YYYY"
        value={editing ? typed : display} aria-invalid={!!typed && !value}
        onFocus={event => { setOpen(false); event.currentTarget.select(); }}
        onBlur={() => { if (value) setTyped(null); }}
        onKeyDown={event => {
          if (event.key === "ArrowDown") { event.preventDefault(); setOpen(true); }
        }}
        onChange={event => {
          const text = event.target.value;
          const iso = parseDate(text.trim());
          setTyped(text);
          onChange(iso >= min && iso <= max ? iso : "");
        }}/>
      <button ref={trigger} type="button" aria-label={"Choose " + label.toLowerCase()} aria-haspopup="dialog"
        aria-controls={open ? id + "-calendar" : undefined} aria-expanded={open} onClick={() => setOpen(!open)}>
        <CalendarDays size={15} aria-hidden="true"/>
      </button>
    </span>
    {open && createPortal(<div className="popover date-picker" role="dialog" aria-label={label}
      id={id + "-calendar"} ref={panel} onKeyDown={handleKey}>
      <CalendarGrid value={value} min={min} max={max} onChange={choose}/>
      <div className="date-actions">
        <button type="button" onClick={() => choose("")}>Clear</button>
        <button type="button" onClick={() => choose(max)}>Today</button>
      </div>
    </div>, document.body)}
  </div>;
}
