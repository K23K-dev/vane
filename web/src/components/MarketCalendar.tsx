import { useEffect, useState } from "react";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import { fetchJson } from "../lib/api";
import "./MarketCalendar.css";

type Release = {date: string; time_et: string | null; title: string; source_url: string};
type Schedule = {events: Release[]; warnings: string[]; fetched_at: string};

export default function MarketCalendar() {
  const [data, setData] = useState<Schedule | null>(null);
  const [failed, setFailed] = useState(false);
  const now = new Date();
  const easternDay = now.toLocaleDateString("en-CA", {timeZone:"America/New_York"});
  const easternTime = now.toLocaleTimeString("en-GB", {timeZone:"America/New_York", hour:"2-digit", minute:"2-digit"});
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    fetchJson("/api/calendar", controller.signal).then(value => {
      if (!controller.signal.aborted) setData(value as Schedule);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [easternDay]);
  const visible = (data?.events ?? []).filter(event => event.date > easternDay ||
    (event.date === easternDay && (!event.time_et || event.time_et >= easternTime))).slice(0, 5);
  return <section className="market-calendar" aria-label="Economic calendar">
    <h2><CalendarDays aria-hidden="true"/>Economic calendar</h2>
    {visible.length > 0 ? <ul>{visible.map(event => {
      const day = new Date(event.date + "T12:00:00Z");
      const month = day.toLocaleDateString("en-US", {month: "short", timeZone:"UTC"});
      const year = event.date.slice(0,4);
      return <li key={event.date + event.title}>
        <a className="market-calendar-event" href={event.source_url} target="_blank" rel="noreferrer">
          <time dateTime={event.date}>
            <span>{month}{year !== easternDay.slice(0,4) && " " + year}</span>
            <b>{day.getUTCDate()}</b>
          </time>
          <div className="market-calendar-release">
            <strong>{event.title}</strong>
            {event.time_et && <small>{event.time_et.slice(0,5)} ET</small>}
          </div>
          <ArrowUpRight aria-hidden="true"/>
        </a>
      </li>;
    })}</ul> : <p role="status">{failed ? "The release calendar is unavailable." : !data ? "Loading the release calendar…" : "No scheduled releases."}</p>}
    {data?.warnings?.length ? <details className="market-calendar-notes"><summary>Calendar coverage</summary><p>{data.warnings.join(" ")}</p></details> : null}
  </section>;
}
