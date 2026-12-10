import { useEffect, useState } from "react";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import { fetchJson } from "../lib/api";
import { formatDate } from "../lib/format";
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
const weekday = new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "UTC" });
const easternTime = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "America/New_York" });

export default function EarningsCalendar({ saved, onUpdate }: {
  saved: SavedEarnings | null;
  onUpdate: (value: SavedEarnings) => void;
}) {
  const [failed, setFailed] = useState(false);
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
  return <main className="earnings-page">
    <header className="earnings-title">
      <h1>Earnings calendar</h1>
      {data?.end_date && data.end_date >= today && <span className="earnings-range">
        <CalendarDays aria-hidden="true"/>{formatDate(today, today)} – {formatDate(data.end_date, today)}
      </span>}
    </header>
    {days.size ? <div className="earnings-agenda">
      <div className="earnings-columns" aria-hidden="true">
        <span>Report date</span><span>Company</span><span>Reporting time</span><span>Date status</span>
      </div>
      {Array.from(days, ([day, reports]) => <section className="earnings-day" key={day} aria-labelledby={"reports-" + day}>
        <h2 id={"reports-" + day}><time dateTime={day}>
          {formatDate(day, today)}<span>{weekday.format(new Date(day + "T12:00:00Z"))}</span>
        </time></h2>
        <ul>{reports.map(event => <li key={event.symbol}>
          <a href={tradingViewStockChart(event.symbol, event.exchange)} target="_blank" rel="noreferrer"
            title={`Open ${event.symbol} on TradingView`}>
            <span className="earnings-company"><strong>{event.symbol}</strong><span>{event.company}</span></span>
            <span className="earnings-session">{event.session ?? "Time TBD"}</span>
            <span className="earnings-status" data-confirmed={event.status === "Confirmed"}>{event.status ?? "Unverified"}</span>
            <ArrowUpRight aria-hidden="true"/>
          </a>
        </li>)}</ul>
      </section>)}
    </div> : <p className="earnings-empty" role="status">{failed || data?.warnings?.length ? "Earnings dates are currently unavailable." : data ? "No upcoming earnings in this period." : "Loading earnings dates…"}</p>}
    {!!days.size && (failed || !!data?.warnings?.length) && <details className="earnings-notes"><summary>Earnings data notes</summary>{failed && <p>The last refresh failed.</p>}{data?.warnings.map(w => <p key={w}>{w}</p>)}</details>}
  </main>;
}
