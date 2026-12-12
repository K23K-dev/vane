import { useEffect, useId, useState } from "react";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import { fetchJson } from "../lib/api";
import { pollVisible } from "../lib/refresh";
import { formatDate, timeEastern, todayEastern } from "../lib/format";
import { recentlyLoaded, useTabCache, type Release, type Schedule } from "../lib/tabCache";
import "./MarketCalendar.css";

const weekday = new Intl.DateTimeFormat("en-US", {weekday: "long", timeZone: "UTC"});
const previewSize = 5;

function groupByDay(events: Release[]) {
  const days = new Map<string, Release[]>();
  for (const event of events) {
    const releases = days.get(event.date);
    if (releases) releases.push(event);
    else days.set(event.date, [event]);
  }
  return [...days];
}

function releaseTime(value: string | null) {
  if (!value) return "Time TBD";
  const hour = Number(value.slice(0, 2));
  return `${hour % 12 || 12}:${value.slice(3, 5)} ${hour < 12 ? "AM" : "PM"} ET`;
}

function ReleaseDay({ date, releases, today, next }: {
  date: string; releases: Release[]; today: string; next: boolean;
}) {
  const label = (date === today ? "Today" : weekday.format(new Date(date))) + ", " + formatDate(date, today);
  return <li className="market-calendar-day" data-next={next}>
    <div className="market-calendar-date">
      <time dateTime={date}>{label}</time>
      {next && <span>Next</span>}
    </div>
    {releases.map(event => {
      const time = releaseTime(event.time_et);
      return <a key={event.title + time} href={event.source_url} target="_blank" rel="noreferrer"
        className="market-calendar-event" aria-label={event.title + ", " + label + ", " + time}>
        <strong>{event.title}<ArrowUpRight aria-hidden="true"/></strong>
        <span>{time}</span>
      </a>;
    })}
  </li>;
}

export default function MarketCalendar({ revision = 0 }: { revision?: number }) {
  const cache = useTabCache();
  const [data, setData] = useState<Schedule | null>(() =>
    cache.calendar?.day === todayEastern() ? cache.calendar.data : null);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [filter, setFilter] = useState("");
  const listId = useId();
  const now = new Date();
  const easternDay = todayEastern(now);
  const easternTime = timeEastern(now);
  useEffect(() => pollVisible(async signal => {
    const saved = cache.calendar;
    if (saved?.revision === revision && saved.day === todayEastern() && recentlyLoaded(saved.received)) return;
    try {
      const schedule = await fetchJson<Schedule>("/api/calendar", signal);
      if (signal.aborted) return;
      cache.calendar = { data: schedule, received: Date.now(), revision, day: todayEastern() };
      setData(schedule);
      setFailed(false);
    } catch { if (!signal.aborted) setFailed(true); }
  }), [cache, revision]);
  const upcoming = (data?.events ?? []).filter(event => event.date > easternDay ||
    (event.date === easternDay && (!event.time_et || event.time_et >= easternTime)));
  const types = [...new Set(upcoming.map(event => event.title))].sort();
  const active = expanded && types.includes(filter) ? filter : "";
  const visible = expanded ? upcoming.filter(event => !active || event.title === active) : upcoming.slice(0, previewSize);
  const sourceFailure = !!data?.unavailable_sources?.length;
  return <section className="market-panel market-calendar" aria-label="Economic calendar">
    <div className="market-calendar-head">
      <h2>Economic calendar</h2>
      {(expanded || upcoming.length > previewSize) && <button type="button" aria-expanded={expanded} aria-controls={listId}
        onClick={() => { setExpanded(!expanded); setFilter(""); }}>
        {expanded ? "Show less" : "Full schedule"}<ChevronDown aria-hidden="true"/>
      </button>}
    </div>
    {expanded && <div className="market-calendar-tools">
      <div className="market-calendar-filter">
        <select aria-label="Filter economic releases" value={active} onChange={event => setFilter(event.target.value)}>
          <option value="">All releases</option>
          {types.map(type => <option key={type} value={type}>{type}</option>)}
        </select>
        <ChevronDown aria-hidden="true"/>
      </div>
      <span aria-live="polite">{visible.length} {visible.length === 1 ? "event" : "events"}</span>
    </div>}
    {visible.length > 0 ? <ol id={listId} key={expanded ? "all-" + active : "preview"} className="market-calendar-list" data-expanded={expanded}>
      {groupByDay(visible).map(([date, releases], i) =>
        <ReleaseDay key={date} date={date} releases={releases} today={easternDay} next={!active && i === 0}/>
      )}
    </ol> : <p role="status">{failed || sourceFailure ? "The release calendar is unavailable." : !data ? "Loading the release calendar…" : "No scheduled releases."}</p>}
    {!!visible.length && (failed || sourceFailure) && <p role="status">
      {failed ? "Refresh failed. Showing the last available schedule." : "Some release dates could not be refreshed."}
    </p>}
  </section>;
}
