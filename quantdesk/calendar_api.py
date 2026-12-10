from __future__ import annotations

import re
from calendar import month_abbr, month_name
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from threading import Lock
from time import sleep
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter
from pydantic import BaseModel, Field

from quantdesk.cache import DiskCache
from quantdesk.settings import Settings

EASTERN = ZoneInfo("America/New_York")
BLS = "https://www.bls.gov/schedule/news_release/bls.ics"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FRED_RELEASES = "https://fred.stlouisfed.org/releases/calendar"
FRED_IDS = {"Consumer Price Index": 10, "Employment Situation": 50}
NY_FED_CALENDARS = "https://www.newyorkfed.org/research/calendars/"
CENTRAL = ZoneInfo("America/Chicago")
RELEASE_PAGES = {
    "Consumer Price Index": "https://www.bls.gov/schedule/news_release/cpi.htm",
    "Employment Situation": "https://www.bls.gov/schedule/news_release/empsit.htm",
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


class Schedule(BaseModel):
    fetched_at: datetime
    events: list[CalendarEvent]


class EconomicCalendar(Schedule):
    warnings: list[str]
    source_fetched_at: dict[str, datetime] = Field(default_factory=dict)
    unavailable_sources: list[str] = Field(default_factory=list)


def _bls_schedule(text: str) -> list[CalendarEvent]:
    # iCalendar continuation lines start with a space or tab.
    text = re.sub(r"\r?\n[ \t]", "", text)
    events = []
    for body in re.findall(r"BEGIN:VEVENT\r?\n(.*?)\r?\nEND:VEVENT", text, re.DOTALL):
        fields = dict(line.split(":", 1) for line in body.splitlines() if ":" in line)
        title = fields.get("SUMMARY")
        if title not in RELEASE_PAGES or fields.get("STATUS") == "CANCELLED":
            continue
        start = next(
            (
                (key, value)
                for key, value in fields.items()
                if key.split(";")[0] == "DTSTART"
            ),
            None,
        )
        if not start:
            continue
        key, value = start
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
        events.append(
            CalendarEvent(
                date=day, time_et=clock, title=title, source_url=RELEASE_PAGES[title]
            )
        )
    return events


def _fred_release(html: str, title: str, release: int, source_url: str) -> list[CalendarEvent]:
    page = BeautifulSoup(html, "html.parser")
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


def _fred_schedule(client: httpx.Client, now: datetime) -> list[CalendarEvent]:
    today = now.astimezone(EASTERN).date()
    # Include the last release so the calendar can show its published coverage
    # even when the publisher has yet to schedule next month's dates.
    start, end = today - timedelta(days=45), today + timedelta(days=183)
    events = []
    for title, rid in FRED_IDS.items():
        if events:
            sleep(1)  # FRED requests a one-second crawl delay.
        response = client.get(FRED_RELEASES, params={"rid": rid, "vs": start.isoformat(), "ve": end.isoformat()})
        response.raise_for_status()
        rows = _fred_release(response.text, title, rid, str(response.url))
        valid = [event for event in rows if start <= event.date <= end]
        if not valid:
            raise ValueError("Unrecognized FRED release calendar")
        events.extend(valid)
    return events


def _ny_fed_month(html: str, month: date, url: str) -> list[CalendarEvent]:
    page = BeautifulSoup(html, "html.parser")
    # Unpublished months redirect to a branded error page that also returns 200.
    label = f"{month_name[month.month]} {month.year}"
    if not any(cell.get_text(strip=True) == label for cell in page.select("td.ts-data-table-head")):
        return []
    eastern_times = "all eastern time" in page.get_text(" ", strip=True).lower()
    events = []
    for link in page.select("td .ts-accordion-content a"):
        title = link.get_text(strip=True)
        if title not in RELEASE_PAGES:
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
                match = re.fullmatch(r"\(([01]\d|2[0-3]):([0-5]\d)\)", str(sibling).strip())
                if match:
                    clock = f"{match[1]}:{match[2]}"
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
            response = client.get(url)
            response.raise_for_status()
        except httpx.HTTPError:
            continue
        events.extend(_ny_fed_month(response.text, target, url))
    return events


def _fed_schedule(html: str) -> list[CalendarEvent]:
    page = BeautifulSoup(html, "html.parser")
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


class CalendarService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self.lock = Lock()

    def _load(
        self, url: str, client: httpx.Client, now: datetime
    ) -> tuple[Schedule | None, str | None]:
        label = "BLS" if url == BLS else "Federal Reserve"

        def cached(max_age: int) -> Schedule | None:
            data = self.cache.get_json(
                "economic-calendar", url, max_age_seconds=max_age
            )
            if data is not None:
                try:
                    return Schedule.model_validate(data)
                except ValueError:
                    pass
            return None

        saved = cached(4 * 3600)
        if saved is not None:
            return saved, None
        try:
            response = client.get(url)
            response.raise_for_status()
            events = _bls_schedule(response.text) if url == BLS else _fed_schedule(response.text)
        except httpx.HTTPError:
            events = []
        if not events and url == BLS:
            try:
                events = _fred_schedule(client, now)
            except (httpx.HTTPError, ValueError):
                events = _ny_fed_schedule(client, now)
        if not events:
            saved = cached(7 * 86400)
            if saved is not None:
                return (
                    saved,
                    f"{label} calendar unavailable. Showing the schedule saved on {saved.fetched_at.date()}.",
                )
            return None, f"{label} calendar is currently unavailable."
        schedule = Schedule(events=events, fetched_at=now)
        self.cache.put_json("economic-calendar", url, schedule.model_dump(mode="json"))
        return schedule, None

    def upcoming(self, client: httpx.Client, now: datetime) -> EconomicCalendar:
        local = now.astimezone(EASTERN)
        today = local.date()
        end = today + timedelta(days=183)
        events = {}
        warnings = []
        fetched = {}
        unavailable = []
        with self.lock, ThreadPoolExecutor(max_workers=2) as workers:
            sources = list(
                workers.map(lambda url: self._load(url, client, now), (BLS, FED))
            )
        for url, (schedule, warning) in zip((BLS, FED), sources):
            group = "BLS" if url == BLS else "Federal Reserve"
            if warning:
                warnings.append(warning)
                unavailable.append(group)
            if schedule is None:
                continue
            fetched[group] = schedule.fetched_at
            last = max(event.date for event in schedule.events)
            if url == BLS and (last.year, last.month) < (end.year, end.month):
                source = schedule.events[0].source_url
                publisher = "BLS"
                if source.startswith(FRED_RELEASES):
                    publisher = "FRED"
                elif source.startswith(NY_FED_CALENDARS):
                    publisher = "The New York Fed"
                warnings.append(f"{publisher} currently lists CPI and jobs releases through {last:%B %Y}.")
            if url == FED and end - last > timedelta(days=75):
                warnings.append(
                    f"The Federal Reserve meeting calendar currently extends through {last:%B %Y}."
                )
            for event in schedule.events:
                if today <= event.date <= end:
                    if (
                        event.date == today
                        and event.time_et
                        and event.time_et < local.strftime("%H:%M")
                    ):
                        continue
                    events[event.date, event.time_et or "", event.title] = event
        return EconomicCalendar(
            events=[events[key] for key in sorted(events)],
            warnings=warnings,
            fetched_at=min(fetched.values(), default=now),
            source_fetched_at=fetched,
            unavailable_sources=unavailable,
        )


@lru_cache(maxsize=1)
def calendar_service() -> CalendarService:
    return CalendarService(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/calendar", response_model=EconomicCalendar)
def economic_calendar() -> EconomicCalendar:
    with httpx.Client(
        timeout=6,
        follow_redirects=True,
        headers={"User-Agent": "Disclosed/0.1 local research calendar"},
    ) as client:
        return calendar_service().upcoming(client, datetime.now(UTC))
