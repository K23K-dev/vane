import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from quantdesk import daily_refresh


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-12-10T20:00:00+00:00", "2026-12-09T18:30:00-05:00"),
    ("2026-12-10T23:30:00+00:00", "2026-12-10T18:30:00-05:00"),
    ("2026-07-13T14:00:00+00:00", "2026-07-10T18:30:00-04:00"),
    ("2026-11-01T18:00:00+00:00", "2026-10-30T18:30:00-04:00"),
])
def test_most_recent_weekday_refresh_uses_eastern_time(now, expected):
    assert daily_refresh.latest_scheduled_run(datetime.fromisoformat(now)).isoformat() == expected


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-07-13T13:34:00+00:00", "2026-07-10T15:55:00-04:00"),
    ("2026-07-13T13:35:00+00:00", "2026-07-13T09:35:00-04:00"),
    ("2026-12-10T20:54:00+00:00", "2026-12-10T09:35:00-05:00"),
    ("2026-12-10T20:55:00+00:00", "2026-12-10T15:55:00-05:00"),
])
def test_morning_and_afternoon_options_slots(now, expected):
    assert daily_refresh.latest_options_run(datetime.fromisoformat(now)).isoformat() == expected


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-12-10T14:34:59+00:00", "2026-12-10T09:35:00-05:00"),
    ("2026-12-10T14:35:00+00:00", "2026-12-10T15:55:00-05:00"),
    ("2026-12-10T20:55:00+00:00", "2026-12-10T18:30:00-05:00"),
    ("2026-10-30T22:30:00+00:00", "2026-11-02T09:35:00-05:00"),
])
def test_hosted_scheduler_next_weekday_slot(now, expected):
    assert daily_refresh.next_refresh_time(datetime.fromisoformat(now)).isoformat() == expected


def test_hosted_refresh_runs_off_event_loop_and_stops(tmp_path, monkeypatch):
    async def check():
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        calls = []

        def refresh(path, **kwargs):
            calls.append((path, kwargs))
            loop.call_soon_threadsafe(stop.set)
            return 0

        monkeypatch.setattr(daily_refresh, "run", refresh)
        await asyncio.wait_for(daily_refresh.maintain_hosted_cache(tmp_path, stop), timeout=2)
        assert calls == [(tmp_path, {"if_due": True})]
    asyncio.run(check())


def test_partial_run_keeps_other_results_and_can_retry(tmp_path, monkeypatch):
    path = tmp_path / "daily-refresh.json"
    calls = []

    def success():
        calls.append(True)
        return {"ok": True}

    def fail():
        raise ValueError("provider unavailable")

    for section in ("_market", "_calendar", "_puts", "_earnings"):
        monkeypatch.setattr(daily_refresh, section, success)
    monkeypatch.setattr(daily_refresh, "_calendar", fail)
    assert daily_refresh.run(tmp_path, if_due=True) == 1
    first = daily_refresh._read_status(path)
    assert first["status"] == "partial"
    assert first["sections"]["calendar"] == {"ok": False, "error": "ValueError"}
    assert len(calls) == 3

    monkeypatch.setattr(daily_refresh, "_calendar", success)
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert len(calls) == 7
    assert daily_refresh._read_status(path)["status"] == "complete"
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert len(calls) == 7

    # Catch up a missing options run without repeating a completed evening.
    (tmp_path / "options-refresh.json").unlink()
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert len(calls) == 8
    assert set(daily_refresh._read_status(tmp_path / "options-refresh.json")["sections"]) == {"puts"}

    # A software update can introduce a new feed after this slot was recorded.
    status = daily_refresh._read_status(path)
    del status["sections"]["earnings"]
    daily_refresh._write_status(path, status)
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert len(calls) == 12
    assert daily_refresh._read_status(path)["sections"]["earnings"]["ok"]

    # Completed records from a previous version can have extra sections.
    status = daily_refresh._read_status(path)
    status["sections"]["retired"] = {"ok": True}
    daily_refresh._write_status(path, status)
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert set(daily_refresh._read_status(path)["sections"]) == {"puts", "market", "calendar", "earnings"}


@pytest.mark.parametrize("warnings", [[], ["The earnings calendar is temporarily unavailable."]])
def test_earnings_status_distinguishes_valid_empty_calendar_from_outage(monkeypatch, warnings):
    now = datetime.fromisoformat("2026-12-10T23:30:00+00:00")
    def load(*, wait):
        assert wait is True
        return SimpleNamespace(source="EarningsNxt", events=[], fetched_at=now, end_date=now.date(), warnings=warnings)
    monkeypatch.setattr(daily_refresh, "earnings_calendar", load)
    status = daily_refresh._earnings()
    assert status["ok"] == (not warnings)
    assert status["events"] == 0 and status["warnings"] == warnings


@pytest.mark.parametrize(("setup", "fallback", "issue", "ok"), [
    (True, False, None, True),
    (False, False, None, True),
    (False, True, None, False),
    (False, False, "Vendor temporarily unavailable", False),
])
def test_quote_fallbacks_and_provider_health(monkeypatch, setup, fallback, issue, ok):
    snapshot = SimpleNamespace(
        puts=[SimpleNamespace(bid=None if setup else 2, ask=None if setup else 3, iv=None if setup else .29)],
        quote_fallback=fallback, quote_setup_required=setup, quote_issue=issue,
        quote_date=None, quote_as_of=None, expiry=None, source="vendor",
    )
    monkeypatch.setattr(daily_refresh, "qqq_puts", lambda **_: snapshot)
    result = daily_refresh._puts()
    assert result["ok"] is ok
    assert result["vendor_ivs"] == int(not setup)
