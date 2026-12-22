from __future__ import annotations

import re
from calendar import month_abbr, month_name
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache, partial
from threading import Lock
from time import sleep
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.cache import DiskCache
from backend.feed_http import calendar_client
from backend.health import observe
from backend.market.sessions import EASTERN
from backend.settings import PAGES_URL, Settings, is_serverless

CALENDAR_HORIZON = timedelta(days=183)
RELEASE_TIME = r"(?:[01]\d|2[0-3]):[0-5]\d"
BLS = "https://www.bls.gov/schedule/news_release/bls.ics"
BLS_MIRROR = f"{PAGES_URL}/bls-calendar.json"
CLAIMS_MIRROR = f"{PAGES_URL}/fred-claims.json"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FRED_RELEASES = "https://fred.stlouisfed.org/releases/calendar"
FRED_IDS = {"Consumer Price Index": 10, "Employment Situation": 50, "Producer Price Index": 46}
CLAIMS_REPORT = "Unemployment Insurance Weekly Claims Report"
CLAIMS = "Initial jobless claims"
BEA = "https://www.bea.gov/news/schedule"
BEA_ICS = BEA + "/ics/online-calendar-subscription.ics"
RETAIL = "https://www.census.gov/retail/release_schedule.html"
NY_FED_CALENDARS = "https://www.newyorkfed.org/research/calendars/"
CENTRAL = ZoneInfo("America/Chicago")
RELEASE_PAGES = {
    "Consumer Price Index": "https://www.bls.gov/schedule/news_release/cpi.htm",
    "Employment Situation": "https://www.bls.gov/schedule/news_release/empsit.htm",
    "Producer Price Index": "https://www.bls.gov/schedule/news_release/ppi.htm",
}
CALENDAR_GROUPS = {
    "BLS": set(RELEASE_PAGES),
    "Federal Reserve": {"FOMC policy decision"},
    "BEA": {"GDP", "PCE inflation"},
    "Census Bureau": {"Retail sales"},
    "FRED": {CLAIMS},
}
NY_FED_LABELS = {
    "Initial Claims": CLAIMS,
    "Producer Price Index (PPI)": "Producer Price Index",
    "Advance Retail Sales": "Retail sales",
    "Personal Income and the PCE Deflator": "PCE inflation",
    "Consumer Price Index": "Consumer Price Index",
    "Employment Situation": "Employment Situation",
}
MONTHS = {
    s.lower(): i for names in (month_abbr, month_name) for i, s in enumerate(names) if i
}
router = APIRouter()


class CalendarEvent(BaseModel):
    date: date
    time_et: str | None
    title: str
    source_url: str

    def is_upcoming(self, local: datetime) -> bool:
        return self.date > local.date() or (
            self.date == local.date() and (not self.time_et or self.time_et >= local.strftime("%H:%M"))
        )

    def sort_key(self) -> tuple[date, str, str]:
        return self.date, self.time_et or "", self.title


class Schedule(BaseModel):
    fetched_at: datetime
    events: list[CalendarEvent]


def validate_bls_schedule(schedule: Schedule, now: datetime) -> Schedule:
    """Reject error pages, truncated tables and unexpected source links before use."""
    if not schedule.fetched_at.tzinfo or schedule.fetched_at > now:
        raise ValueError("Invalid BLS verification time")
    start = schedule.fetched_at.astimezone(EASTERN).date()
    dates: dict[str, set[date]] = {title: set() for title in RELEASE_PAGES}
    for row in schedule.events:
        if (row.title not in RELEASE_PAGES or row.source_url != RELEASE_PAGES[row.title]
                or not re.fullmatch(RELEASE_TIME, row.time_et or "")
                or row.date in dates[row.title] or not start <= row.date <= start + timedelta(days=730)):
            raise ValueError("Invalid BLS release")
        dates[row.title].add(row.date)
    if any(sum(day <= start + CALENDAR_HORIZON for day in days) < 3 for days in dates.values()):
        raise ValueError("Incomplete BLS release schedule")
    return schedule


class EconomicCalendar(Schedule):
    warnings: list[str]
    source_fetched_at: dict[str, datetime] = Field(default_factory=dict)
    unavailable_sources: list[str] = Field(default_factory=list)
    release_fetched_at: dict[str, datetime] = Field(default_factory=dict)
    unavailable_releases: list[str] = Field(default_factory=list)

    def release(self, group: str, title: str) -> tuple[list[CalendarEvent], datetime | None]:
        rows = [event for event in self.events if event.title == title]
        stamp = self.release_fetched_at.get(title)
        # Legacy snapshots only dated the whole calendar or each provider.
        if stamp is None and rows:
            stamp = self.source_fetched_at.get(group, self.fetched_at)
        return rows, stamp


def _ical_events(text: str) -> Iterator[tuple[str, date, str | None]]:
    # iCalendar continuation lines start with a space or tab.
    text = re.sub(r"\r?\n[ \t]", "", text)
    for body in re.findall(r"BEGIN:VEVENT\r?\n(.*?)\r?\nEND:VEVENT", text, re.DOTALL):
        fields = dict(line.split(":", 1) for line in body.splitlines() if ":" in line)
        title = fields.get("SUMMARY")
        if not title or fields.get("STATUS") == "CANCELLED":
            continue
        key = next((k for k in fields if k.partition(";")[0] == "DTSTART"), None)
        if key is None:
            continue
        value = fields[key]
        try:
            if re.fullmatch(r"\d{8}", value):
                day = date.fromisoformat(value)
                clock = None
            else:
                if value.endswith("Z"):
                    zone = UTC
                elif key.lower() in {
                    "dtstart;tzid=us-eastern",
                    "dtstart;tzid=america/new_york",
                }:
                    zone = EASTERN
                else:
                    continue
                stamp = (
                    datetime.strptime(value.removesuffix("Z"), "%Y%m%dT%H%M%S")
                    .replace(tzinfo=zone)
                    .astimezone(EASTERN)
                )
                day = stamp.date()
                clock = stamp.strftime("%H:%M")
        except ValueError:
            continue
        yield title.replace(r"\,", ","), day, clock


def _bls_schedule(text: str) -> list[CalendarEvent]:
    return [
        CalendarEvent(date=day, time_et=clock, title=title, source_url=RELEASE_PAGES[title])
        for title, day, clock in _ical_events(text) if title in RELEASE_PAGES
    ]


def _parse_html(html: str):
    # Only live calendar downloads need the HTML parser.
    from bs4 import BeautifulSoup

    return BeautifulSoup(html, "html.parser")


def _bls_page(html: str, title: str) -> list[CalendarEvent]:
    page = _parse_html(html)
    if not any(title.lower() in h.get_text(" ", strip=True).lower() for h in page.select("h1, h2")):
        return []
    events = []
    for row in page.select("table.release-list tbody tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cells) != 3:
            continue
        try:
            # The first column is the reference period, not the release date.
            day = datetime.strptime(cells[1].replace(".", ""), "%b %d, %Y").date()
            clock = datetime.strptime(cells[2], "%I:%M %p").strftime("%H:%M")
        except ValueError:
            continue
        events.append(CalendarEvent(date=day, time_et=clock, title=title, source_url=RELEASE_PAGES[title]))
    return events


def _bea_schedule(text: str, year: int) -> list[CalendarEvent]:
    events = []
    for name, day, clock in _ical_events(text):
        if name.startswith("Personal Income and Outlays,"):
            title = "PCE inflation"
        elif re.match(r"^(GDP|Gross Domestic Product)(?: \(|,).*?\b(?:Advance|Second|Third) Estimate\b", name):
            title = "GDP"
        else:
            continue
        url = BEA + ("/next-year" if day.year > year else "")
        events.append(CalendarEvent(date=day, time_et=clock, title=title, source_url=url))
    return events


def _retail_schedule(html: str) -> list[CalendarEvent]:
    page = _parse_html(html)
    # The adjoining monthly and e-commerce tables describe different releases.
    heading = next((h for h in page.select("h2, h3")
                    if h.get_text(" ", strip=True) == "Advance Monthly Retail Trade Report"), None)
    table = heading.find_next("table") if heading else None
    if table is None:
        return []
    rows = table.select("tr")
    header = rows[0].get_text(" ", strip=True) if rows else ""
    match = re.fullmatch(r"Data Month Release Date at (\d{1,2}:\d{2} [ap]m)", header, re.IGNORECASE)
    if not match:
        return []
    clock = datetime.strptime(match[1], "%I:%M %p").strftime("%H:%M")
    events = []
    for row in rows[1:]:
        cells = row.find_all("td")
        if len(cells) != 2:
            continue
        try:
            day = datetime.strptime(cells[1].get_text(strip=True), "%B %d, %Y").date()
        except ValueError:
            continue
        events.append(CalendarEvent(date=day, time_et=clock, title="Retail sales", source_url=RETAIL))
    return events


def _fred_release(html: str, title: str, release: int, source_url: str) -> list[CalendarEvent]:
    page = _parse_html(html)
    link = f'a[href="/release?rid={release}"]'
    anchor = page.select_one(f"table {link}")
    table = anchor.find_parent("table") if anchor else None
    if table is None:
        return []
    central_times = "All times are US Central Time." in page.get_text(" ", strip=True)
    events = []
    day = None
    for row in table.select("tbody tr"):
        header = row.select_one("td[colspan] span")
        if header:
            try:
                day = datetime.strptime(header.get_text(strip=True), "%A %B %d, %Y").date()
            except ValueError:
                day = None
            continue
        cells = row.find_all("td", recursive=False)
        name = row.select_one(link)
        if day is None or len(cells) != 2 or not name or name.get_text(strip=True) != title:
            continue
        clock = None
        event_day = day
        if central_times:
            try:
                local = datetime.strptime(cells[0].get_text(strip=True), "%I:%M %p").time()
                eastern = datetime.combine(day, local, CENTRAL).astimezone(EASTERN)
                clock, event_day = eastern.strftime("%H:%M"), eastern.date()
            except ValueError:
                pass
        events.append(CalendarEvent(date=event_day, time_et=clock, title=title, source_url=source_url))
    return events


def _fred_schedule(client: httpx.Client, today: date, title: str) -> list[CalendarEvent]:
    name, rid = (CLAIMS_REPORT, 180) if title == CLAIMS else (title, FRED_IDS[title])
    end = today + CALENDAR_HORIZON
    response = client.get(FRED_RELEASES, params={"rid": rid, "vs": today.isoformat(), "ve": end.isoformat()})
    response.raise_for_status()
    rows = _fred_release(response.text, name, rid, str(response.url))
    return [row.model_copy(update={"title": title}) for row in rows if today <= row.date <= end]


def _verify_claims(schedule: Schedule, now: datetime) -> Schedule:
    if not schedule.fetched_at.tzinfo or not timedelta() <= now - schedule.fetched_at < timedelta(days=7):
        raise ValueError("Invalid claims verification time")
    start = schedule.fetched_at.astimezone(EASTERN).date()
    end = start + CALENDAR_HORIZON
    source = f"{FRED_RELEASES}?rid=180&vs={start}&ve={end}"
    seen = set()
    for row in schedule.events:
        if (row.title != CLAIMS or row.source_url != source or row.date in seen
                or not start <= row.date <= end
                or (row.time_et is not None and not re.fullmatch(RELEASE_TIME, row.time_et))):
            raise ValueError("Invalid weekly claims event")
        seen.add(row.date)
    local = now.astimezone(EASTERN)
    if not any(row.is_upcoming(local) for row in schedule.events):
        raise ValueError("No upcoming claims dates")
    return schedule


def _published_claims(client: httpx.Client, now: datetime) -> Schedule | None:
    try:
        response = client.get(CLAIMS_MIRROR).raise_for_status()
        return _verify_claims(Schedule.model_validate_json(response.content), now)
    except (httpx.HTTPError, ValueError, OverflowError):
        return None


def build_claims_schedule(client: httpx.Client, now: datetime) -> Schedule | None:
    """GitHub Actions preserves the last verified schedule when the release page is empty."""
    try:
        rows = _fred_schedule(client, now.astimezone(EASTERN).date(), CLAIMS)
        return _verify_claims(Schedule(fetched_at=now, events=rows), now)
    except (httpx.HTTPError, ValueError):
        return _published_claims(client, now)


def _ny_fed_month(html: str, month: date, url: str) -> list[CalendarEvent]:
    page = _parse_html(html)
    # Unpublished months redirect to a branded error page that also returns 200.
    label = f"{month_name[month.month]} {month.year}"
    if not any(cell.get_text(strip=True) == label for cell in page.select("td.ts-data-table-head")):
        return []
    eastern_times = "all eastern time" in page.get_text(" ", strip=True).lower()
    events = []
    for link in page.select("td .ts-accordion-content a"):
        name = link.get_text(strip=True)
        title = NY_FED_LABELS.get(name)
        if re.fullmatch(r"Gross Domestic Product (1st|2nd|3rd) Release", name):
            title = "GDP"
        if not title:
            continue
        day_text = link.find_parent("td").find("div", recursive=False)
        day_number = day_text.find(string=True, recursive=False) if day_text else None
        try:
            day = month.replace(day=int(day_number.strip()))
        except (AttributeError, ValueError):
            continue
        clock = None
        if eastern_times:
            # Each report has its own time immediately after its anchor. Stop
            # before the next report if this one has no time.
            for sibling in link.next_siblings:
                if sibling.name == "br" or not str(sibling).strip():
                    continue
                match = re.fullmatch(rf"\(({RELEASE_TIME})\)", str(sibling).strip())
                if match:
                    clock = match[1]
                break
        events.append(CalendarEvent(title=title, date=day, time_et=clock, source_url=url))
    return events


def _ny_fed_schedule(client: httpx.Client, now: datetime) -> list[CalendarEvent]:
    month = now.astimezone(EASTERN).date().replace(day=1)
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    events = []
    for target in (month, next_month):
        url = f"{NY_FED_CALENDARS}i-{month_abbr[target.month].lower()}{target:%y}.html"
        try:
            html = _read(client, url)
        except httpx.HTTPError:
            continue
        events.extend(_ny_fed_month(html, target, url))
    return events


def _fed_schedule(html: str) -> list[CalendarEvent]:
    page = _parse_html(html)
    events = []
    for panel in page.select(".panel"):
        heading = panel.select_one(".panel-heading")
        if heading is None:
            continue
        match = re.fullmatch(
            r"(\d{4}) FOMC Meetings", heading.get_text(" ", strip=True)
        )
        if not match:
            continue
        year = int(match[1])
        for row in panel.select(".fomc-meeting"):
            # Strategy meetings and conference calls are distinct from rate decisions.
            if re.search(
                "strategy meeting|conference call|notation vote",
                row.get_text(" ", strip=True),
                re.IGNORECASE,
            ):
                continue
            month_cell = row.select_one(".fomc-meeting__month")
            day_cell = row.select_one(".fomc-meeting__date")
            if not month_cell or not day_cell:
                continue
            names = month_cell.get_text(strip=True).lower().split("/")
            month = MONTHS.get(names[-1].strip())
            days = re.fullmatch(
                r"(\d{1,2})(?:\s*[-–—]\s*(\d{1,2}))?\*?", day_cell.get_text(strip=True)
            )
            if not month or not days:
                continue
            end_year = year + int(
                len(names) > 1 and MONTHS.get(names[0].strip(), 0) > month
            )
            try:
                day = date(end_year, month, int(days[2] or days[1]))
            except ValueError:
                continue
            events.append(
                CalendarEvent(
                    date=day, time_et=None, title="FOMC policy decision", source_url=FED
                )
            )
    return events


def _fed_clock(html: str, day: date) -> str | None:
    page = _parse_html(html)
    month = page.select_one(".row-title h4")
    if not month or month.get_text(strip=True) != day.strftime("%B %Y"):
        return None
    for label in page.select(".col-xs-7 > p"):
        if label.get_text(strip=True) != "FOMC Meeting":
            continue
        row = label.find_parent("div", class_="row")
        stamp = row.select_one(".col-xs-2 p") if row else None
        number = row.select_one(".col-xs-3 p") if row else None
        if stamp and number and number.get_text(strip=True) == str(day.day):
            try:
                return datetime.strptime(stamp.get_text(strip=True).replace(".", ""), "%I:%M %p").strftime("%H:%M")
            except ValueError:
                continue
    return None


def _read(client: httpx.Client, url: str) -> str:
    response = client.get(url)
    response.raise_for_status()
    return response.text


def _meetings(client: httpx.Client, today: date) -> list[CalendarEvent]:
    events = _fed_schedule(_read(client, FED))
    # The long-range schedule publishes dates only. Use the matching monthly
    # calendar for near-term times, never a press conference or prior meeting.
    for event in events:
        if today <= event.date <= today + timedelta(days=35):
            url = f"https://www.federalreserve.gov/newsevents/{event.date:%Y-%B}.htm"
            try:
                clock = _fed_clock(_read(client, url), event.date)
            except httpx.HTTPError:
                continue
            if clock:
                event.time_et, event.source_url = clock, url
    return events


class CalendarService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self.lock = Lock()

    def _cached(self, title: str, now: datetime) -> Schedule | None:
        data = self.cache.get_json("economic-calendar", f"v2:{title}", max_age_seconds=7 * 86400)
        if not data:
            return None
        try:
            saved = Schedule.model_validate(data)
            if (saved.fetched_at.tzinfo and timedelta() <= now - saved.fetched_at < timedelta(days=7)
                    and saved.events and all(row.title == title for row in saved.events)):
                return saved
        except ValueError:
            pass
        return None

    @staticmethod
    def _download(client: httpx.Client, now: datetime, needed: set[str]) -> dict[str, Schedule]:
        local = now.astimezone(EASTERN)
        today = local.date()
        end = today + CALENDAR_HORIZON
        results: dict[str, list[CalendarEvent]] = {}

        def add(rows: list[CalendarEvent], wanted: set[str]) -> None:
            for event in rows:
                # An elapsed release from this morning must not suppress the
                # next provider or overwrite a schedule that still has dates.
                if event.title in wanted and event.date <= end and event.is_upcoming(local):
                    results.setdefault(event.title, []).append(event)

        # A historical-only BLS iCalendar file can lag the individual release
        # tables by a year. Prefer the tables and fall back per missing report.
        jobs: list[Callable[[], list[CalendarEvent]]] = []
        for title, url in RELEASE_PAGES.items():
            if title in needed:
                jobs.append(lambda title=title, url=url: _bls_page(_read(client, url), title))
        if "FOMC policy decision" in needed:
            jobs.append(lambda: _meetings(client, today))
        if needed & CALENDAR_GROUPS["BEA"]:
            jobs.append(lambda: _bea_schedule(_read(client, BEA_ICS), today.year))
        if "Retail sales" in needed:
            jobs.append(lambda: _retail_schedule(_read(client, RETAIL)))
        serverless = is_serverless()
        if CLAIMS in needed and not serverless:
            jobs.append(lambda: _fred_schedule(client, today, CLAIMS))

        def fetch(job: Callable[[], list[CalendarEvent]]) -> list[CalendarEvent]:
            try:
                return job()
            except (httpx.HTTPError, ValueError):
                return []

        with ThreadPoolExecutor(max_workers=6) as workers:
            mirror = workers.submit(_published_claims, client, now) if serverless and CLAIMS in needed else None
            for rows in workers.map(fetch, jobs):
                add(rows, needed)
            claims = mirror.result() if mirror else None
            if claims:
                add(claims.events, {CLAIMS})

        missing_bls = (needed - results.keys()) & CALENDAR_GROUPS["BLS"]
        if missing_bls:
            add(fetch(lambda: _bls_schedule(_read(client, BLS))), missing_bls)
        # Vercel uses the New York Fed and the verified BLS backup for missing dates.
        if missing_bls and not serverless:
            used_fred = CLAIMS in needed
            for title in sorted(missing_bls - results.keys()):
                if used_fred:
                    sleep(1)  # Respect FRED's minimum interval between requests.
                add(fetch(partial(_fred_schedule, client, today, title)), {title})
                used_fred = True

        missing = (needed - results.keys()) - CALENDAR_GROUPS["Federal Reserve"]
        # FRED can stop at year end before its next annual schedule appears.
        # Extend only with published New York Fed dates, never inferred Thursdays.
        last_claim = max((event.date for event in results.get(CLAIMS, [])), default=None)
        extend_claims = last_claim is not None and last_claim < today + timedelta(days=35)
        if missing or extend_claims:
            backup = _ny_fed_schedule(client, now)
            add(backup, missing)
            if extend_claims:
                add([row for row in backup if row.date > last_claim], {CLAIMS})
        return {
            title: Schedule(events=rows, fetched_at=claims.fetched_at if title == CLAIMS and claims else now)
            for title, rows in results.items()
        }

    def upcoming(self, client: httpx.Client | None, now: datetime) -> EconomicCalendar:
        local = now.astimezone(EASTERN)
        today = local.date()
        end = today + CALENDAR_HORIZON
        events = {}
        warnings = []
        fetched = {}
        release_stamps = {}
        unavailable = []
        with self.lock:
            # Independent cache entries let one table fail without discarding
            # the other releases or assigning an old report a new fetch time.
            titles = set().union(*CALENDAR_GROUPS.values())
            schedules = {title: self._cached(title, now) for title in titles}
            needed = {title for title, saved in schedules.items()
                      if not saved or now - saved.fetched_at >= timedelta(hours=4)
                      or not any(row.date >= today for row in saved.events)}
            if needed:
                if client is None:
                    client = calendar_client.get()
                updates = self._download(client, now, needed)
                for title, schedule in updates.items():
                    self.cache.put_json("economic-calendar", f"v2:{title}", schedule.model_dump(mode="json"))
                    schedules[title] = schedule
                needed.difference_update(updates)

        for group, group_titles in CALENDAR_GROUPS.items():
            missing = group_titles & needed
            if missing:
                unavailable.append(group)
                if missing == group_titles:
                    warnings.append(f"{group} calendar is currently unavailable.")
                else:
                    warnings.append(f"{group} calendar unavailable for {', '.join(sorted(missing))}.")
            for title in sorted(group_titles):
                schedule = schedules[title]
                if schedule is None:
                    continue
                rows = [event for event in schedule.events if event.date >= today]
                if not rows:
                    continue
                stamp = schedule.fetched_at
                release_stamps[title] = stamp
                fetched[group] = min(stamp, fetched.get(group, stamp))
                if title in missing:
                    warnings.append(f"Showing the {title} schedule saved on {stamp.astimezone(EASTERN):%Y-%m-%d}.")
                latest = max(rows, key=lambda event: event.date)
                gap = {"FOMC policy decision": 75, CLAIMS: 7}.get(title, 35)
                if (end - latest.date).days > gap:
                    source = latest.source_url
                    publisher = group
                    if source.startswith(FRED_RELEASES):
                        publisher = "FRED"
                    elif source.startswith(NY_FED_CALENDARS):
                        publisher = "The New York Fed"
                    warnings.append(f"{publisher} currently lists {title.lower()} dates through {latest.date:%b %d, %Y}.")
                for event in rows:
                    if event.date <= end and event.is_upcoming(local):
                        events[event.sort_key()] = event
        return EconomicCalendar(
            events=[events[key] for key in sorted(events)],
            warnings=warnings,
            fetched_at=min(fetched.values(), default=now),
            source_fetched_at=fetched,
            unavailable_sources=unavailable,
            release_fetched_at=release_stamps,
            unavailable_releases=sorted(needed),
        )


@lru_cache(maxsize=1)
def calendar_service() -> CalendarService:
    return CalendarService(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/calendar", response_model=EconomicCalendar)
def economic_calendar() -> EconomicCalendar:
    schedule = calendar_service().upcoming(None, datetime.now(UTC))
    observe("calendar", schedule.fetched_at, fallback=bool(schedule.unavailable_sources))
    return schedule
