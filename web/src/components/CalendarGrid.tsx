import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { validDate } from "../lib/format";
import "./CalendarGrid.css";

type View = "day" | "month" | "year";
type Props = { value: string; min: string; max: string; onChange: (date: string) => void };

const weekdays = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const months = ["January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"];

function iso(year: number, month: number, day: number) {
  return new Date(Date.UTC(year, month, day)).toISOString().slice(0, 10);
}

export default function CalendarGrid({value, min, max, onChange}: Props) {
  const [view, setView] = useState<View>("day");
  const [cursor, setCursor] = useState(() => value > min && value <= max && validDate(value) ? value : max);
  const active = useRef<HTMLButtonElement>(null);
  const date = new Date(cursor);
  const year = date.getUTCFullYear(), month = date.getUTCMonth(), day = date.getUTCDate();
  const firstYear = year - (year - Number(min.slice(0, 4))) % 12;
  const offset = new Date(Date.UTC(year, month, 1)).getUTCDay();
  const days = view === "day", years = view === "year";
  const unit = days ? "month" : years ? "12 years" : "year";
  const page = days ? 1 : years ? 144 : 12;
  const columns = days ? 7 : 3;
  const heading = years ? firstYear + " – " + (firstYear + 11) : days ? months[month] + " " + year : String(year);
  const period = (date: string) => date.slice(0, days ? 10 : years ? 4 : 7);

  useLayoutEffect(() => { active.current?.focus({preventScroll: true}); }, [cursor, view]);

  function move(next: string) {
    setCursor(next < min ? min : next > max ? max : next);
  }
  function shift(count: number) {
    // Clamp to the target month's last day so January 31 advances to February.
    const last = new Date(Date.UTC(year, month + count + 1, 0)).getUTCDate();
    move(iso(year, month + count, Math.min(last, day)));
  }
  function navigate(event: KeyboardEvent) {
    const start = days ? date.getUTCDay() : years ? year - firstYear : month;
    const steps: Record<string, number> = {
      ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns,
      Home: -start, End: (days ? 6 : 11) - start,
    };
    if (event.key === "PageUp" || event.key === "PageDown") {
      shift((event.key === "PageUp" ? -1 : 1) * (days && event.shiftKey ? 12 : page));
    } else if (Object.hasOwn(steps, event.key)) {
      if (days) move(iso(year, month, day + steps[event.key]));
      else shift(steps[event.key] * (years ? 12 : 1));
    } else return;
    event.preventDefault();
  }
  function cell(index: number) {
    const stamp = days ? iso(year, month, index + 1 - offset) : years ? iso(firstYear + index, 0, 1) : iso(year, index, 1);
    const key = period(stamp);
    const focused = key === period(cursor);
    const selected = value !== min && key === period(value);
    const text = days ? Number(stamp.slice(8)) : years ? key : months[index].slice(0, 3);
    const label = days ? months[Number(stamp.slice(5, 7)) - 1] + " " + text + ", " + stamp.slice(0, 4)
      : years ? key : months[index];
    function choose() {
      if (days) return onChange(stamp);
      shift(years ? (firstYear + index - year) * 12 : index - month);
      setView(years ? "month" : "day");
    }
    return <td key={key} aria-selected={selected}>
      <button type="button" ref={focused ? active : null} tabIndex={focused ? 0 : -1}
        aria-label={label} aria-current={days && stamp === max ? "date" : undefined}
        data-outside={days && stamp.slice(0, 7) !== cursor.slice(0, 7)}
        disabled={key < period(min) || key > period(max)} onClick={choose}>{text}</button>
    </td>;
  }
  const first = years ? iso(firstYear, 0, 1) : iso(year, days ? month : 0, 1);
  const next = years ? iso(firstYear + 12, 0, 1) : iso(year, days ? month + 1 : 12, 1);

  return <div className="calendar-grid">
    <div className="calendar-nav">
      {days && <button type="button" aria-label="Choose month" onClick={() => setView("month")}>
        {months[month]}<ChevronDown size={13} aria-hidden="true"/>
      </button>}
      {years ? <span>{heading}</span> : <button type="button" aria-label="Choose year" onClick={() => setView("year")}>
        {year}<ChevronDown size={13} aria-hidden="true"/>
      </button>}
      <button type="button" aria-label={"Previous " + unit} disabled={first <= min} onClick={() => shift(-page)}>
        <ChevronLeft size={16} aria-hidden="true"/>
      </button>
      <button type="button" aria-label={"Next " + unit} disabled={next > max} onClick={() => shift(page)}>
        <ChevronRight size={16} aria-hidden="true"/>
      </button>
    </div>
    <table role="grid" aria-label={heading} onKeyDown={navigate}>
      {days && <thead><tr>{weekdays.map(name => <th key={name} scope="col" aria-label={name}>{name.slice(0, 2)}</th>)}</tr></thead>}
      <tbody>{Array.from({length: days ? 6 : 4}, (_, row) => <tr key={row}>
        {Array.from({length: columns}, (_, col) => cell(row * columns + col))}
      </tr>)}</tbody>
    </table>
  </div>;
}
