import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, Landmark, Moon, RefreshCw, Search, Sunrise, X } from "lucide-react";
import { money, timeEastern, todayEastern } from "../../lib/format";
import { tradingViewStockChart } from "../../lib/tradingView";
import { CompanyLogo } from "../../components/CompanyLogo";
import Dropdown from "../../components/Dropdown";
import { LoadingRows } from "../../components/Loading";
import { useCalendar, type EarningsEvent, type Release } from "./useCalendar";
import "./Calendar.css";

type CalendarEvent = EarningsEvent | Release;
const categories = ["All events", "Earnings", "Economic"] as const;
type Category = typeof categories[number];
const fullDate = new Intl.DateTimeFormat("en-US", { dateStyle: "full", timeZone: "UTC" });
const weekday = new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const dayLabel = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const asDate = (day: string) => new Date(day + "T00:00:00Z");
const dayMs = 86_400_000;
const isoDay = (stamp: number) => new Date(stamp).toISOString().slice(0, 10);
const reportCount = (count: number) => count + (count === 1 ? " report" : " reports");
function eventCounts(events: CalendarEvent[]) {
  const releases = events.filter(event => "title" in event).length;
  const reports = events.length - releases;
  return {
    earnings: reports ? reportCount(reports) : "",
    economic: releases ? releases + (releases === 1 ? " release" : " releases") : "",
  };
}
const indexFilters = [
  ["all", "All"], ["is_sp500", "S&P 500"], ["is_nasdaq100", "Nasdaq-100"],
] as const;
type DateNavigation = {
  dates: string[];
  days: Map<string, CalendarEvent[]>;
  selected: string;
  onSelect: (day: string) => void;
};
type IndexFilter = typeof indexFilters[number][0];
const capFormat = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 1 });

function MonthPicker({ today, selected, end, dates, days, onSelect }: DateNavigation & { today: string; end: string }) {
  const table = useRef<HTMLTableElement>(null);
  const selectedDate = asDate(selected);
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
    onSelect(dates.find(day => day.startsWith(prefix)) ?? (start < today ? today : start));
  }
  function moveDay(event: KeyboardEvent<HTMLButtonElement>) {
    const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    const offset = offsets[event.key];
    if (!offset) return;
    event.preventDefault();
    const target = isoDay(selectedDate.getTime() + offset * dayMs);
    if (target < today || target > end) return;
    onSelect(target);
    requestAnimationFrame(() => table.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus());
  }

  return <section className="panel earnings-calendar">
    <div className="earnings-toolbar">
      <h2>{monthLabel}</h2>
      <div className="earnings-controls">
        <button type="button" aria-label="Previous month" disabled={isoDay(first) <= today} onClick={() => changeMonth(-1)}><ChevronLeft aria-hidden="true"/></button>
        <button type="button" onClick={() => onSelect(today)}>Today</button>
        <button type="button" aria-label="Next month" disabled={isoDay(next) > end} onClick={() => changeMonth(1)}><ChevronRight aria-hidden="true"/></button>
      </div>
    </div>
    <table className="earnings-month" ref={table} aria-label={monthLabel + " calendar"}>
      <thead><tr>{weekdays.map(day => <th scope="col" key={day}>{day}</th>)}</tr></thead>
      <tbody key={monthLabel}>{Array.from({ length: weekCount }, (_, week) => <tr key={week}>
        {weekdays.map((_, column) => {
          const stamp = gridStart + (7 * week + column) * dayMs;
          const day = isoDay(stamp);
          const outside = stamp < first || stamp >= next;
          const available = !outside && day >= today && day <= end;
          const { earnings, economic } = eventCounts(days.get(day) ?? []);
          const label = [earnings, economic].filter(Boolean).join(" · ") || "0 events";
          return <td key={day} data-outside={outside}>
            <button type="button" className="earnings-date" disabled={!available}
              aria-label={fullDate.format(stamp) + (available ? ", " + label : "")}
              aria-pressed={day === selected} aria-current={day === today ? "date" : undefined}
              tabIndex={day === selected ? 0 : -1} onClick={() => onSelect(day)} onKeyDown={moveDay}>
              <span className="earnings-number">{Number(day.slice(-2))}</span>
              {available && <span className="calendar-dots" aria-hidden="true">
                {earnings && <i className="earnings-dot"/>}
                {economic && <i className="economic-dot"/>}
              </span>}
            </button>
          </td>;
        })}
      </tr>)}</tbody>
    </table>
  </section>;
}

function DateShortcuts({ dates, days, selected, onSelect }: DateNavigation) {
  const total = dates.reduce((sum, day) => sum + days.get(day)!.length, 0);
  return <section className="panel earnings-shortcuts" aria-label="Upcoming events">
    <header><h2>Upcoming</h2><span>{total} {total === 1 ? "event" : "events"}</span></header>
    <div>
      {dates.map(day => {
        const date = asDate(day);
        const entries = days.get(day)!;
        const onlyReleases = entries.every(event => "title" in event);
        const preview = entries.slice(0, onlyReleases ? 1 : 3);
        const names = preview.map(event => "symbol" in event ? event.symbol : event.title).join(", ");
        return <button key={day} type="button" aria-pressed={selected === day}
          aria-label={`Show events from ${fullDate.format(date)}: ${names}`}
          title={names + (entries.length > preview.length ? ` and ${entries.length - preview.length} more` : "")}
          onClick={() => onSelect(day)}>
          <span>{weekdays[date.getUTCDay()]}</span>
          <time dateTime={day}>{dayLabel.format(date)}</time>
          <span className="earnings-preview">
            {preview.map(event => "symbol" in event ? <CompanyLogo key={event.symbol} symbol={event.symbol}/> :
              onlyReleases ? <span className="release-name" key={event.title}>{event.title}</span> :
              <Landmark key={event.title + event.time_et} size={15} aria-hidden="true"/>)}
            {entries.length > preview.length && <span>+{entries.length - preview.length}</span>}
          </span>
        </button>;
      })}
    </div>
  </section>;
}

function ReportRow({ event }: { event: EarningsEvent }) {
  return <li>
    <a href={tradingViewStockChart(event.symbol, event.exchange)} target="_blank" rel="noreferrer"
      title={`Open ${event.symbol} on TradingView`}>
      <span className="earnings-company">
        <CompanyLogo symbol={event.symbol}/><strong>{event.symbol}</strong><span>{event.company}</span>
      </span>
      <span className="earnings-stat" data-empty={event.market_cap == null}>
        <small title="Reports are sorted by market cap">Market cap</small>
        {event.market_cap == null ? "—" : capFormat.format(event.market_cap)}
      </span>
      <span className="earnings-stat" data-empty={event.expected_eps == null}>
        <small><span className="sr-only">Expected EPS</span><span aria-hidden="true">Est. EPS</span></small>{money(event.expected_eps)}
      </span>
      <span className="earnings-stat earnings-move" data-empty={event.implied_move_pct == null}>
        <small>Implied move</small>{event.implied_move_pct == null ? "—" : "±" + event.implied_move_pct.toFixed(2) + "%"}
      </span>
      <span className="earnings-timing">
        <span className="earnings-session">
          {event.session === "Before open" && <Sunrise aria-hidden="true"/>}
          {event.session === "After close" && <Moon aria-hidden="true"/>}
          {event.session ?? "Time TBD"}
        </span>
        <span className="earnings-status" data-confirmed={event.status === "Confirmed"}>{event.status ?? "Unverified"}</span>
      </span>
      <ArrowUpRight aria-hidden="true" className="earnings-link-icon"/>
    </a>
  </li>;
}

function ReleaseRow({ event }: {event: Release}) {
  const hour = Number(event.time_et?.slice(0, 2));
  const time = event.time_et ? `${hour % 12 || 12}:${event.time_et.slice(3, 5)} ${hour < 12 ? "AM" : "PM"} ET` : "Time TBD";
  return <li>
    <a className="economic-release" href={event.source_url} target="_blank" rel="noreferrer">
      <Landmark size={17} aria-hidden="true"/><strong>{event.title}</strong>
      <span>{time}</span><ArrowUpRight size={16} aria-hidden="true"/>
    </a>
  </li>;
}

function EventDay({ day, today, events, empty }: { day: string; today: string; events: CalendarEvent[]; empty: ReactNode }) {
  const date = asDate(day);
  const { earnings, economic } = eventCounts(events);
  return <section className="panel earnings-day" aria-labelledby={"events-" + day}>
    <header>
      <h2 id={"events-" + day} aria-label={fullDate.format(date)}>
        <time dateTime={day} aria-current={day === today ? "date" : undefined}>
          <span className="agenda-number">{date.getUTCDate()}</span>
          <span>{weekday.format(date)}{day === today && <small>Today</small>}</span>
          <span className="agenda-month">{monthYear.format(date)}</span>
        </time>
      </h2>
      {!!events.length && <div className="agenda-counts">
        {earnings && <span><i className="earnings-dot"/>{earnings}</span>}
        {economic && <span><i className="economic-dot"/>{economic}</span>}
      </div>}
    </header>
    {events.length
      ? <ul>{events.map(event => "symbol" in event
        ? <ReportRow key={event.symbol} event={event}/>
        : <ReleaseRow key={event.title + event.time_et} event={event}/>)}</ul>
      : empty}
  </section>;
}

export default function Calendar() {
  const { earnings, releases, refresh } = useCalendar();
  const { data, failed } = earnings;
  const [category, setCategory] = useState<Category>("All events");
  const [release, setRelease] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const [filter, setFilter] = useState<IndexFilter>("all");
  const [query, setQuery] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const now = new Date();
  const today = todayEastern(now);
  const time = timeEastern(now);
  const showReports = category !== "Economic";
  const showReleases = category !== "Earnings";
  const term = query.trim().toLowerCase();
  // Sort each feed once per update. Searching and navigating dates reuse the same order.
  const reports = useMemo(() => [...(data?.events ?? [])].sort((a, b) =>
    (b.market_cap ?? 0) - (a.market_cap ?? 0)), [data]);
  const schedule = useMemo(() => [...(releases.data?.events ?? [])].sort((a, b) =>
    (a.time_et ?? "99:99").localeCompare(b.time_et ?? "99:99")), [releases.data]);
  const upcoming = showReports ? reports.filter(event => {
    if (event.date < today || (event.date === today && time >= "09:30" && event.session === "Before open")) return false;
    return !term || event.symbol.toLowerCase().includes(term) || event.company.toLowerCase().includes(term);
  }) : [];
  const upcomingReleases = showReleases ? schedule.filter(event =>
    event.date > today || (event.date === today && (!event.time_et || event.time_et >= time))) : [];
  const titles = category === "Economic" ? [...new Set(upcomingReleases.map(event => event.title))].sort() : [];
  const activeRelease = titles.includes(release) ? release : "";

  const days = new Map<string, CalendarEvent[]>();
  function add(event: CalendarEvent) {
    const entries = days.get(event.date);
    if (entries) entries.push(event);
    else days.set(event.date, [event]);
  }

  // Within each day, timed releases come first, followed by companies in market-cap order.
  let end = showReports && data && data.end_date > today ? data.end_date : today;
  for (const event of upcomingReleases) {
    if (event.date > end) end = event.date;
    if (activeRelease && activeRelease !== event.title) continue;
    if (!term || event.title.toLowerCase().includes(term)) add(event);
  }
  let unknownMembership = 0;
  for (const event of upcoming) {
    if (filter !== "all" && !event[filter]) {
      if (event[filter] == null) unknownMembership++;
    } else add(event);
  }

  const dates = [...days.keys()].sort();
  const selected = picked && picked >= today && picked <= end ? picked : dates[0] ?? today;
  const visibleDates = [selected, ...dates.filter(day => day > selected)];
  const reportWarning = failed || !!data?.warnings.length;
  const releaseWarning = releases.failed || !!releases.data?.unavailable_sources?.length;
  const loading = (showReports && !data && !failed) || (showReleases && !releases.data && !releases.failed);
  const empty = !days.size && loading ? <LoadingRows label="Loading events…" rows={5}/>
    : <p className="earnings-empty" role="status">
      {!days.size && term ? category === "Earnings" ? "No matching companies." : "No matching events."
        : !days.size && filter !== "all" ? "No reports match this index in the current calendar."
        : "No events listed for this date."}
    </p>;

  function changeCategory(next: Category) {
    if (category === next) return;
    setCategory(next);
    setQuery("");
    setRelease("");
    setFilter("all");
    setPicked(null);
  }
  function changeFilter(key: IndexFilter) {
    if (filter === key) return;
    setFilter(key);
    if (picked && !upcoming.some(event => event.date === picked && (key === "all" || event[key]))) {
      setPicked(null);
    }
  }
  function changeQuery(value: string) {
    setQuery(value);
    setPicked(null);
  }
  function selectDate(day: string) {
    setPicked(day);
    if (workspace.current && workspace.current.getBoundingClientRect().top < 0) {
      workspace.current.scrollIntoView({ block: "start" });
    }
  }

  const navigation = { dates, days, selected, onSelect: selectDate };
  const searchLabel = category === "Earnings" ? "Search ticker or company" : "Search companies or releases";
  return <main className="earnings-page">
    <header className="earnings-title">
      <h1>Calendar</h1>
      <button type="button" className="market-refresh" aria-label="Refresh calendar" title="Refresh calendar"
        disabled={earnings.loading || releases.loading} onClick={refresh}>
        <RefreshCw size={15} aria-hidden="true"/><span>Refresh</span>
      </button>
    </header>
    <div className="earnings-tools">
      <div className="earnings-filters calendar-types" role="group" aria-label="Event type">
        {categories.map(name => <button type="button" key={name} aria-pressed={category === name}
          onClick={() => changeCategory(name)}>
          {name !== "All events" && <i className={name === "Earnings" ? "earnings-dot" : "economic-dot"}/>}{name}
        </button>)}
      </div>
      <div className="calendar-search-tools">
        {category === "Economic" ?
          <Dropdown label="Filter economic releases" hideLabel value={activeRelease}
            options={[{value: "", label: "All releases"}, ...titles.map(title => ({value: title, label: title}))]}
            onChange={value => { setRelease(value); setPicked(null); }}/> :
          <div className="earnings-search">
            <Search aria-hidden="true"/>
            <input type="search" ref={search} aria-label={searchLabel} placeholder={searchLabel}
              value={query} onChange={event => changeQuery(event.target.value)}/>
            {query && <button type="button" aria-label="Clear search" onClick={() => {
              changeQuery("");
              search.current?.focus();
            }}><X aria-hidden="true"/></button>}
          </div>}
        {category === "Earnings" && <div className="earnings-filters" role="group" aria-label="Filter by index">
          {indexFilters.map(([key, label]) =>
            <button type="button" key={key} aria-pressed={filter === key}
              onClick={() => changeFilter(key)}>{label}</button>)}
        </div>}
      </div>
    </div>
    {showReleases && releaseWarning && <p className="earnings-coverage" role="status">
      {!releases.data?.events.length ? "Economic releases are currently unavailable."
        : releases.failed ? "Refresh failed. Showing the last available schedule." : "Some release dates could not be refreshed."}
    </p>}
    {showReports && reportWarning && !data?.events.length &&
      <p className="earnings-coverage" role="status">Earnings dates are currently unavailable.</p>}
    {unknownMembership > 0 && <p className="earnings-coverage" role="status">
      Index membership unavailable for {reportCount(unknownMembership)}. Select All to see them.
    </p>}
    <div className="earnings-layout" ref={workspace}>
      <div className="earnings-sidebar">
        <MonthPicker today={today} end={end} {...navigation}/>
        {!!dates.length && <DateShortcuts {...navigation}/>}
      </div>
      <div className="earnings-agenda">
        {visibleDates.map(day => <EventDay key={day} day={day} today={today} events={days.get(day) ?? []} empty={empty}/>)}
      </div>
    </div>
    {showReports && reportWarning && data && <details className="earnings-notes"><summary>Earnings data notes</summary>
      {failed && <p>The last refresh failed.</p>}{data.warnings.map(w => <p key={w}>{w}</p>)}
    </details>}
  </main>;
}
