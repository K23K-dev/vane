"""Supplement gaps in the hosted calendar with verified BLS schedules."""

import logging
from datetime import datetime, timedelta

import httpx

from backend.calendars.economic import (
    BLS_MIRROR, CALENDAR_HORIZON, EASTERN, RELEASE_PAGES, CalendarEvent,
    EconomicCalendar, Schedule, validate_bls_schedule,
)
from backend.settings import PROJECT_ROOT

BUNDLE = PROJECT_ROOT / "data" / "bls-calendar.json"
log = logging.getLogger(__name__)


def load_backup(now: datetime, client: httpx.Client | None = None) -> Schedule | None:
    # A dashboard request only reads the bundled file. The scheduled job can
    # also reach the independently refreshed copy published by GitHub Actions.
    candidates = []
    try:
        candidates.append(validate_bls_schedule(Schedule.model_validate_json(BUNDLE.read_bytes()), now))
    except (OSError, ValueError) as exc:
        log.warning("BLS bundle unavailable (%s)", type(exc).__name__)
    if client is not None:
        try:
            response = client.get(BLS_MIRROR).raise_for_status()
            candidates.append(validate_bls_schedule(Schedule.model_validate_json(response.content), now))
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("BLS mirror unavailable (%s)", type(exc).__name__)
    return max(candidates, key=lambda item: item.fetched_at, default=None)


def supplement_bls(calendar: EconomicCalendar, now: datetime,
                   client: httpx.Client | None = None) -> EconomicCalendar:
    local = now.astimezone(EASTERN)
    end = local.date() + CALENDAR_HORIZON
    missing = set(calendar.unavailable_releases)
    short = set()
    for title in RELEASE_PAGES:
        rows, stamp = calendar.release("BLS", title)
        upcoming = [e for e in rows if e.is_upcoming(local) and e.date <= end]
        # A short secondary feed can run out at year end. Keep any dates it
        # positively reports, including a reschedule in the current month.
        if not upcoming and (stamp or "BLS" in calendar.unavailable_sources or title in missing):
            short.add(title)
        elif upcoming and (title in missing or (
            all(e.source_url != RELEASE_PAGES[title] for e in upcoming)
            and max(e.date for e in upcoming) < end - timedelta(days=35)
        )):
            short.add(title)
    if not short:
        return calendar
    backup = load_backup(now, client)
    if not backup:
        return calendar

    events = list(calendar.events)
    release_stamps = calendar.release_fetched_at.copy()
    repaired = set()
    for title in sorted(short):
        rows, stamp = calendar.release("BLS", title)
        rows = [e for e in rows if e.is_upcoming(local) and e.date <= end]
        extra = [e for e in backup.events if e.title == title and e.is_upcoming(local) and e.date <= end]
        if rows and stamp and stamp >= backup.fetched_at:
            last = max(e.date for e in rows)
            extra = [e for e in extra if (e.date.year, e.date.month) > (last.year, last.month)]
        else:
            rows = []
        if not extra:
            continue
        events = [e for e in events if e.title != title] + rows + extra
        release_stamps[title] = backup.fetched_at
        repaired.add(title)
    if not repaired:
        return calendar

    failed = set(calendar.unavailable_sources)
    missing.difference_update(repaired)
    # Allow for the weekly job plus one day of scheduling delay.
    if now - backup.fetched_at > timedelta(days=8):
        missing.update(repaired)
    if missing.intersection(RELEASE_PAGES):
        failed.add("BLS")
    else:
        failed.discard("BLS")
    warnings = [note for note in calendar.warnings if not (
        note.startswith("BLS calendar") or any(
            f"currently lists {title.lower()} dates" in note or note.startswith(
                (f"Showing the {title} schedule", f"Showing {title} from the schedule")
            ) for title in repaired
        )
    )]
    verified = backup.fetched_at.astimezone(EASTERN).date()
    warnings.append(f"Using the BLS schedule verified on {verified} for {', '.join(sorted(repaired))}.")
    if "BLS" in failed:
        warnings.append("BLS calendar unavailable for " + ", ".join(sorted(missing.intersection(RELEASE_PAGES))) + ".")
    source_stamps = calendar.source_fetched_at.copy()
    source_stamps["BLS"] = min(release_stamps[t] for t in RELEASE_PAGES if t in release_stamps)
    return calendar.model_copy(update={
        "events": sorted(events, key=CalendarEvent.sort_key),
        "fetched_at": min(source_stamps.values()), "release_fetched_at": release_stamps,
        "source_fetched_at": source_stamps, "unavailable_sources": sorted(failed),
        "unavailable_releases": sorted(missing), "warnings": warnings,
    })
