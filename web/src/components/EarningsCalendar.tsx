import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowDown, ArrowUpRight, ChevronLeft, ChevronRight, Moon, Search, Sunrise, X } from "lucide-react";
import { fetchJson } from "../lib/api";
import { pollVisible } from "../lib/refresh";
import { money, timeEastern, todayEastern } from "../lib/format";
import { tradingViewStockChart } from "../lib/tradingView";
import "./EarningsCalendar.css";

type EarningsEvent = {
  date: string;
  symbol: string;
  company: string;
  session: string | null;
  status: string | null;
  exchange?: string | null;
  market_cap?: number | null;
  is_sp500?: boolean | null;
  is_nasdaq100?: boolean | null;
  expected_eps?: number | null;
  implied_move_pct?: number | null;
};
type Earnings = { events: EarningsEvent[]; end_date: string; warnings: string[]; refreshing?: boolean };
export type SavedEarnings = { day: string; calendar: Earnings };
const fullDate = new Intl.DateTimeFormat("en-US", { dateStyle: "full", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const dayLabel = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const asDate = (day: string) => new Date(day + "T00:00:00Z");
const dayMs = 86_400_000;
const isoDay = (stamp: number) => new Date(stamp).toISOString().slice(0, 10);
const reportCount = (count: number) => count + (count === 1 ? " report" : " reports");
const indexFilters = [
  ["all", "All"], ["is_sp500", "S&P 500"], ["is_nasdaq100", "Nasdaq-100"],
] as const;
type DateNavigation = {
  dates: string[];
  days: Map<string, EarningsEvent[]>;
  selected: string;
  onSelect: (day: string) => void;
};
type IndexFilter = typeof indexFilters[number][0];
const capFormat = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 1 });

function CompanyLogo({ symbol }: { symbol: string }) {
  const [failed, setFailed] = useState(false);
  const ticker = encodeURIComponent(symbol.replace(/-([A-Z])$/, ".$1"));
  return <span className="earnings-logo" aria-hidden="true" data-fallback={failed}>
    {failed ? symbol.slice(0, 2) : <img src={`https://logoapi.sh/icon/ticker/${ticker}.svg`} alt=""
      loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)}/>}
  </span>;
}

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

  return <section className="earnings-calendar">
    <div className="earnings-toolbar">
      <h2>{monthLabel}</h2>
      <div className="earnings-controls">
        <button type="button" aria-label="Previous month" disabled={isoDay(first) <= today} onClick={() => changeMonth(-1)}><ChevronLeft aria-hidden="true"/></button>
        <button type="button" onClick={() => onSelect(today)}>Today</button>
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
          const entries = days.get(day) ?? [];
          return <td key={day} data-outside={outside}>
            <button type="button" className="earnings-date" disabled={!available}
              aria-label={fullDate.format(stamp) + (available ? ", " + reportCount(entries.length) : "")}
              aria-pressed={day === selected} aria-current={day === today ? "date" : undefined}
              tabIndex={day === selected ? 0 : -1} onClick={() => onSelect(day)} onKeyDown={moveDay}>
              <span className="earnings-number">{Number(day.slice(-2))}</span>
              {available && !!entries.length && <span className="earnings-dot" aria-hidden="true"/>}
            </button>
          </td>;
        })}
      </tr>)}</tbody>
    </table>
  </section>;
}

function DateShortcuts({ dates, days, selected, onSelect }: DateNavigation) {
  const total = dates.reduce((sum, day) => sum + days.get(day)!.length, 0);
  return <section className="earnings-shortcuts" aria-label="Reporting days">
    <header><h2>Upcoming</h2><span>{reportCount(total)}</span></header>
    <div>
      {dates.map(day => {
        const date = asDate(day);
        const reports = days.get(day)!;
        const preview = reports.slice(0, 3);
        const tickers = preview.map(event => event.symbol).join(", ");
        return <button key={day} type="button" aria-pressed={selected === day}
          aria-label={`Show reports from ${fullDate.format(date)}: ${tickers}`}
          title={tickers + (reports.length > 3 ? ` and ${reports.length - 3} more` : "")}
          onClick={() => onSelect(day)}>
          <span>{weekdays[date.getUTCDay()]}</span>
          <time dateTime={day}>{dayLabel.format(date)}</time>
          <span className="earnings-preview">
            {preview.map(event => <CompanyLogo key={event.symbol} symbol={event.symbol}/>)}
            {reports.length > preview.length && <span>+{reports.length - preview.length}</span>}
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
        <small>Market cap</small>{event.market_cap == null ? "—" : capFormat.format(event.market_cap)}
      </span>
      <span className="earnings-stat" data-empty={event.expected_eps == null}>
        <small>Expected EPS</small>{money(event.expected_eps)}
      </span>
      <span className="earnings-stat earnings-move" data-empty={event.implied_move_pct == null}>
        <small>Implied move</small>{event.implied_move_pct == null ? "—" : "±" + event.implied_move_pct.toFixed(2) + "%"}
      </span>
      <span className="earnings-session">
        {event.session === "Before open" && <Sunrise aria-hidden="true"/>}
        {event.session === "After close" && <Moon aria-hidden="true"/>}
        {event.session ?? "Time TBD"}
      </span>
      <span className="earnings-status" data-confirmed={event.status === "Confirmed"}>{event.status ?? "Unverified"}</span>
      <ArrowUpRight aria-hidden="true" className="earnings-link-icon"/>
    </a>
  </li>;
}

function ReportDay({ day, reports, empty }: { day: string; reports: EarningsEvent[]; empty: string }) {
  return <section className="earnings-day" aria-labelledby={"reports-" + day}>
    <header>
      <h2 id={"reports-" + day}><time dateTime={day}>{fullDate.format(asDate(day))}</time></h2>
      {!!reports.length && <span>{reportCount(reports.length)}</span>}
    </header>
    {reports.length
      ? <ul>{reports.map(event => <ReportRow key={event.symbol} event={event}/>)}</ul>
      : <p className="earnings-empty" role="status">{empty}</p>}
  </section>;
}

export default function EarningsCalendar({ saved, onUpdate }: {
  saved: SavedEarnings | null;
  onUpdate: (value: SavedEarnings) => void;
}) {
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [filter, setFilter] = useState<IndexFilter>("all");
  const [query, setQuery] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  useEffect(() => pollVisible(async (signal) => {
    try {
      async function load(path: string) {
        const calendar = await fetchJson<Earnings>(path, signal);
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
  const marketHasOpened = timeEastern(now) >= "09:30";
  const term = query.trim().toLowerCase();
  const upcoming = (data?.events ?? []).filter(event => {
    if (event.date < today || (event.date === today && marketHasOpened && event.session === "Before open")) return false;
    return !term || event.symbol.toLowerCase().includes(term) || event.company.toLowerCase().includes(term);
  });
  const days = new Map<string, EarningsEvent[]>();
  let unknownMembership = 0;
  for (const event of upcoming) {
    if (filter !== "all" && !event[filter]) {
      if (event[filter] == null) unknownMembership++;
      continue;
    }
    const group = days.get(event.date);
    if (group) group.push(event);
    else days.set(event.date, [event]);
  }
  for (const entries of days.values()) {
    entries.sort((a, b) => (b.market_cap ?? 0) - (a.market_cap ?? 0));
  }
  const end = data?.end_date ?? today;
  const reportDays = [...days.keys()].sort();
  const selected = picked && picked >= today && picked <= end ? picked : reportDays[0] ?? today;
  const visibleDates = [selected, ...reportDays.filter(day => day > selected)];
  const unavailable = failed || !!data?.warnings.length;
  const empty = !days.size && !data?.events.length && unavailable ? "Earnings dates are currently unavailable."
    : !days.size && term ? "No matching companies."
    : !days.size && filter !== "all" ? "No reports match this index in the current calendar."
    : "No reports listed for this date.";

  function changeFilter(key: IndexFilter) {
    if (filter === key) return;
    setFilter(key);
    // Only an explicitly chosen date should limit the results when the filter is broadened.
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
    // A date picked from the sticky calendar should bring its first report back into view.
    if (workspace.current && workspace.current.getBoundingClientRect().top < 0) {
      workspace.current.scrollIntoView({ block: "start" });
    }
  }

  const navigation = { dates: reportDays, days, selected, onSelect: selectDate };
  return <main className="earnings-page">
    <header className="earnings-title">
      <h1>Earnings calendar</h1>
      <div className="earnings-tools">
        <div className="earnings-search">
          <Search aria-hidden="true"/>
          <input type="search" ref={search} aria-label="Search ticker or company" placeholder="Search ticker or company"
            value={query} onChange={event => changeQuery(event.target.value)}/>
          {query && <button type="button" aria-label="Clear search" onClick={() => {
            changeQuery("");
            search.current?.focus();
          }}><X aria-hidden="true"/></button>}
        </div>
        <div className="earnings-filters" role="group" aria-label="Filter by index">
          {indexFilters.map(([key, label]) =>
            <button type="button" key={key} aria-pressed={filter === key}
              onClick={() => changeFilter(key)}>{label}</button>)}
        </div>
      </div>
    </header>
    {data && end >= today ? <>
      {unknownMembership > 0 && <p className="earnings-coverage" role="status">
        Index membership unavailable for {reportCount(unknownMembership)}. Select All to see them.
      </p>}
      <div className="earnings-layout" ref={workspace}>
        <div className="panel earnings-sidebar">
          <MonthPicker today={today} end={end} {...navigation}/>
          {!!reportDays.length && <DateShortcuts {...navigation}/>}
        </div>
        <div className="panel earnings-agenda">
          {!!days.size && <div className="earnings-columns" aria-hidden="true">
            <span>Company</span><span>Market cap <ArrowDown size={12}/></span><span>Est. EPS</span>
            <span>Implied move</span><span>Session</span><span>Status</span>
          </div>}
          {visibleDates.map(day => <ReportDay key={day} day={day} reports={days.get(day) ?? []} empty={empty}/>)}
        </div>
      </div>
    </> : <p className="earnings-empty" role="status">{unavailable || data ? "Earnings dates are currently unavailable." : "Loading earnings dates…"}</p>}
    {unavailable && data && <details className="earnings-notes"><summary>Earnings data notes</summary>{failed && <p>The last refresh failed.</p>}{data.warnings.map(w => <p key={w}>{w}</p>)}</details>}
  </main>;
}
