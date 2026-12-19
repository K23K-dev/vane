"""Build the weekly backup of verified BLS release dates."""

import argparse
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx

from backend.cache import atomic_write
from backend.calendars.backup import load_backup
from backend.calendars.economic import (
    RELEASE_PAGES,
    CalendarEvent,
    Schedule,
    _bls_page,
    validate_bls_schedule,
)
from backend.feed_http import calendar_client
from backend.market.sessions import EASTERN

log = logging.getLogger(__name__)


def build(client: httpx.Client, now: datetime) -> Schedule | None:
    local = now.astimezone(EASTERN)
    try:
        events = []
        for title, url in RELEASE_PAGES.items():
            page = client.get(url).raise_for_status().text
            events.extend(row for row in _bls_page(page, title) if row.is_upcoming(local))
        events.sort(key=CalendarEvent.sort_key)
        return validate_bls_schedule(Schedule(fetched_at=now, events=events), now)
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("BLS refresh failed on %s (%s).", now.date(), str(exc).split("\n")[0] or type(exc).__name__)

    # Pages replaces the entire site on every publish. Reuse the newest valid
    # schedule, including its original verification time, when BLS is down.
    saved = load_backup(now, client)
    if saved is None:
        log.warning("No verified BLS schedule to publish on %s.", now.date())
        return None
    log.warning("Keeping BLS schedule verified on %s.", saved.fetched_at.date())
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    schedule = build(calendar_client.get(), datetime.now(UTC))
    if schedule is not None:
        atomic_write(args.output, (schedule.model_dump_json(indent=2) + "\n").encode())
        print(f"Wrote {len(schedule.events)} BLS events verified at {schedule.fetched_at.isoformat()}.")


if __name__ == "__main__":
    main()
