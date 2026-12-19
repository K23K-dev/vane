from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from backend.calendars import backup as calendar_backup
from backend.calendars.backup import supplement_bls
from backend.calendars.economic import (
    BLS_MIRROR,
    CLAIMS,
    FRED_RELEASES,
    RELEASE_PAGES,
    CalendarEvent,
    EconomicCalendar,
    Schedule,
    validate_bls_schedule,
)
from backend.hosted import snapshots as cloud_snapshots

NOW = datetime(2026, 12, 16, 10, tzinfo=UTC)
CPI, JOBS, PPI = RELEASE_PAGES


def partial():
    stamp = NOW - timedelta(hours=10)
    return EconomicCalendar(
        fetched_at=stamp, source_fetched_at={"FRED": stamp, "BLS": stamp},
        release_fetched_at={PPI: stamp, CLAIMS: stamp},
        unavailable_sources=["BLS"], unavailable_releases=[CPI, JOBS],
        events=[CalendarEvent(date="2026-12-17", title=CLAIMS, time_et="08:30", source_url=FRED_RELEASES)],
        warnings=["BLS calendar unavailable for Consumer Price Index, Employment Situation.",
                  "The New York Fed currently lists producer price index dates through Dec 15, 2026.",
                  "FRED currently lists initial jobless claims dates through Dec 31, 2026."],
    )


def test_bundled_schedule_repairs_existing_snapshot_without_network_or_mutation():
    original = partial()
    result = supplement_bls(original, NOW)
    assert original == partial()
    assert not result.unavailable_sources and not result.unavailable_releases
    assert result.events[0] == original.events[0]
    assert len(result.events) == 19
    assert [(e.title, e.date.day, e.time_et) for e in result.events[1:4]] == [
        (JOBS, 8, "08:30"), (CPI, 13, "08:30"), (PPI, 14, "08:30"),
    ]
    assert all(e.date <= date(2027, 6, 17) for e in result.events)
    assert result.warnings[0] == original.warnings[-1]
    assert len(result.warnings) == 2 and "verified on 2026-12-16" in result.warnings[-1]
    assert result.fetched_at == original.fetched_at
    assert supplement_bls(result, NOW) == result


def test_cron_prefers_newer_mirror_and_keeps_official_reschedule(monkeypatch):
    current = partial()
    current.events.append(CalendarEvent(date="2027-01-12", title=PPI, time_et="10:00",
                                        source_url=RELEASE_PAGES[PPI]))
    current.release_fetched_at[PPI] = NOW
    mirror = Schedule.model_validate_json(calendar_backup.BUNDLE.read_bytes())
    mirror.fetched_at = NOW - timedelta(minutes=5)
    mirror.events[0].date = date(2027, 1, 7)

    def respond(request):
        assert str(request.url) == BLS_MIRROR
        return httpx.Response(200, content=mirror.model_dump_json())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(cloud_snapshots, "economic_calendar", lambda: current)
        monkeypatch.setattr(cloud_snapshots.calendar_client, "get", lambda: client)
        monkeypatch.setattr(cloud_snapshots, "datetime", type("Clock", (), {"now": lambda tz: NOW}))
        result = cloud_snapshots._fetch("calendar")
    assert result.release_fetched_at[JOBS] == mirror.fetched_at
    assert result.events[1].date == date(2027, 1, 7)
    assert [e for e in result.events if e.title == PPI] == [current.events[-1]]


def test_short_secondary_feed_keeps_its_own_date_and_adds_only_later_months():
    current = partial()
    current.release_fetched_at[PPI] = NOW
    current.events.append(CalendarEvent(date="2027-01-15", title=PPI, time_et="09:00", source_url=FRED_RELEASES))
    result = supplement_bls(current, NOW)
    prices = [e for e in result.events if e.title == PPI]
    assert prices[0] == current.events[-1]
    assert [e.date.month for e in prices] == list(range(1, 7))
    assert result.release_fetched_at[PPI] < NOW


def test_stale_backup_discloses_age_and_filters_elapsed_eastern_releases():
    now = datetime(2027, 1, 8, 13, 31, tzinfo=UTC)
    current = partial()
    current.events.clear()
    result = supplement_bls(current, now)
    assert next(e.date for e in result.events if e.title == JOBS) == date(2027, 2, 5)
    assert result.unavailable_sources == ["BLS"]
    assert set(result.unavailable_releases) == set(RELEASE_PAGES)
    assert result.release_fetched_at[CPI].date() == date(2026, 12, 16)


@pytest.mark.parametrize("issue", ["url", "timestamp", "time", "duplicate", "incomplete"])
def test_unsafe_or_incomplete_schedules_are_rejected(issue):
    schedule = Schedule.model_validate_json(calendar_backup.BUNDLE.read_bytes())
    if issue == "url":
        schedule.events[0].source_url = "https://example.org/"
    elif issue == "timestamp":
        schedule.fetched_at = NOW + timedelta(days=1)
    elif issue == "time":
        schedule.events[0].time_et = "25:90"
    elif issue == "duplicate":
        schedule.events.append(schedule.events[0])
    else:
        schedule.events = schedule.events[:3]
    with pytest.raises(ValueError):
        validate_bls_schedule(schedule, NOW)
