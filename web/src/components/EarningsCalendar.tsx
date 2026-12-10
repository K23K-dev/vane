import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { fetchJson } from "../lib/api";
import { pollVisible } from "../lib/refresh";
import { todayEastern } from "../lib/puts";
import { tradingViewStockChart } from "../lib/tradingView";
import "./EarningsCalendar.css";

type EarningsEvent = {
  date: string;
  symbol: string;
  company: string;
  session: string | null;
  status: string | null;
  exchange?: string | null;
};
type Earnings = { events: EarningsEvent[]; end_date: string; warnings: string[]; refreshing?: boolean };
export type SavedEarnings = { day: string; calendar: Earnings };
const fullDate = new Intl.DateTimeFormat("en-US", { dateStyle: "full", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const easternTime = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "America/New_York" });
const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const dayMs = 86_400_000;
const isoDay = (stamp: number) => new Date(stamp).toISOString().slice(0, 10);
const reportCount = (count: number) => count + (count === 1 ? " report" : " reports");

export default function EarningsCalendar({ saved, onUpdate }: {
  saved: SavedEarnings | null;
  onUpdate: (value: SavedEarnings) => void;
}) {
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const table = useRef<HTMLTableElement>(null);
  useEffect(() => pollVisible(async (signal) => {
    try {
      async function load(path: string) {
        const calendar = await fetchJson(path, signal) as Earnings;
        if (!signal.aborted) {
          onUpdate({ day: todayEastern(), calendar });
          setFailed(false);
        }
        return calendar;
      }
      const initial = await load("/api/earnings");
      if (!signal.aborted && initial.refreshing) await load("/api/earnings?wait=true");
    } catch { if (!signal.aborted) setFailed(true); }
  }), [onUpdate]);
  const now = new Date();
  const today = todayEastern(now);
  const data = saved?.day === today ? saved.calendar : null;
  const marketHasOpened = easternTime.format(now) >= "09:30";
  const days = new Map<string, EarningsEvent[]>();
  for (const event of data?.events ?? []) {
    if (event.date < today || (event.date === today && event.session === "Before open" && marketHasOpened)) continue;
    const group = days.get(event.date);
    if (group) group.push(event);
    else days.set(event.date, [event]);
  }
  const end = data?.end_date ?? today;
  const reportDays = [...days.keys()].sort();
  const selected = picked && picked >= today && picked <= end ? picked : reportDays[0] ?? today;
  const reports = days.get(selected) ?? [];
  const selectedDate = new Date(selected + "T00:00:00Z");
  const year = selectedDate.getUTCFullYear();
  const month = selectedDate.getUTCMonth();
  const monthLabel = monthYear.format(selectedDate);
  const first = Date.UTC(year, month, 1);
  const next = Date.UTC(year, month + 1, 1);
  const gridStart = first - new Date(first).getUTCDay() * dayMs;
  const weekCount = Math.ceil((next - gridStart) / (7 * dayMs));

  function changeMonth(offset: number) {
    const start = isoDay(Date.UTC(year, month + offset, 1));
    const prefix = start.slice(0, 7);
    setPicked(reportDays.find(day => day.startsWith(prefix)) ?? (start < today ? today : start));
  }
  function moveDay(event: KeyboardEvent<HTMLButtonElement>) {
    const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    const offset = offsets[event.key];
    if (!offset) return;
    event.preventDefault();
    const target = isoDay(selectedDate.getTime() + offset * dayMs);
    if (target < today || target > end) return;
    setPicked(target);
    requestAnimationFrame(() => table.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus());
  }
  const unavailable = failed || !!data?.warnings.length;
  return <main className="earnings-page">
    <header className="earnings-title"><h1>Earnings calendar</h1></header>
    {data && end >= today ? <>
      <section className="earnings-calendar">
        <div className="earnings-toolbar">
          <h2>{monthLabel}</h2>
          <div className="earnings-controls">
            <button type="button" aria-label="Previous month" disabled={isoDay(first) <= today} onClick={() => changeMonth(-1)}><ChevronLeft aria-hidden="true"/></button>
            <button type="button" onClick={() => setPicked(today)}>Today</button>
            <button type="button" aria-label="Next month" disabled={isoDay(next) > end} onClick={() => changeMonth(1)}><ChevronRight aria-hidden="true"/></button>
          </div>
        </div>
        <table className="earnings-month" ref={table} aria-label={monthLabel + " earnings calendar"}>
          <thead><tr>{weekdays.map(day => <th scope="col" key={day}>{day}</th>)}</tr></thead>
          <tbody>{Array.from({ length: weekCount }, (_, week) => <tr key={week}>
            {weekdays.map((_, column) => {
              const stamp = gridStart + (7 * week + column) * dayMs;
              const day = isoDay(stamp);
              const outside = stamp < first || stamp >= next;
              const available = !outside && day >= today && day <= end;
              const entries = available ? days.get(day) ?? [] : [];
              return <td key={day} data-outside={outside}>
                <button type="button" className="earnings-date" disabled={!available}
                  aria-label={fullDate.format(stamp) + (available ? ", " + reportCount(entries.length) : "")}
                  aria-pressed={day === selected} aria-current={day === today ? "date" : undefined}
                  tabIndex={day === selected ? 0 : -1} onClick={() => setPicked(day)} onKeyDown={moveDay}>
                  <span className="earnings-number">{Number(day.slice(-2))}</span>
                  {!!entries.length && <>
                    <span className="earnings-preview">{entries.slice(0, 2).map(event => <span key={event.symbol}>{event.symbol}</span>)}
                      {entries.length > 2 && <span className="earnings-more">+{entries.length - 2}</span>}
                    </span>
                    <span className="earnings-count">{entries.length}</span>
                  </>}
                </button>
              </td>;
            })}
          </tr>)}</tbody>
        </table>
      </section>
      <section className="earnings-day" aria-labelledby="earnings-selected-date">
        <div className="earnings-detail-head">
          <h2 id="earnings-selected-date"><time dateTime={selected}>{fullDate.format(selectedDate)}</time></h2>
          {!!reports.length && <span>{reportCount(reports.length)}</span>}
        </div>
        {reports.length ?
        <ul>{reports.map(event => <li key={event.symbol}>
          <a href={tradingViewStockChart(event.symbol, event.exchange)} target="_blank" rel="noreferrer"
            title={`Open ${event.symbol} on TradingView`}>
            <span className="earnings-company"><strong>{event.symbol}</strong><span>{event.company}</span></span>
            <span className="earnings-session">{event.session ?? "Time TBD"}</span>
            <span className="earnings-status" data-confirmed={event.status === "Confirmed"}>{event.status ?? "Unverified"}</span>
            <ArrowUpRight aria-hidden="true"/>
          </a>
        </li>)}</ul> : <p className="earnings-empty" role="status">{!days.size && unavailable ? "Earnings dates are currently unavailable." : "No reports listed for this date."}</p>}
      </section>
    </> : <p className="earnings-empty" role="status">{unavailable || data ? "Earnings dates are currently unavailable." : "Loading earnings dates…"}</p>}
    {unavailable && data && <details className="earnings-notes"><summary>Earnings data notes</summary>{failed && <p>The last refresh failed.</p>}{data.warnings.map(w => <p key={w}>{w}</p>)}</details>}
  </main>;
}
