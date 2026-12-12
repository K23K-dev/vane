import asyncio
import os
import tempfile
from datetime import datetime
from types import SimpleNamespace

import pytest

from quantdesk import daily_refresh
from quantdesk.cache import DiskCache


@pytest.mark.parametrize("failure", ["write", "fsync", "replace"])
def test_failed_cache_write_keeps_previous_file_and_removes_temporary(tmp_path, monkeypatch, failure):
    cache = DiskCache(tmp_path)
    cache.put_bytes("prices", "QQQ", b"previous value")
    directory = tmp_path / "prices"
    [original] = directory.iterdir()

    def fail(*args):
        raise OSError(failure)

    if failure == "write":
        create = tempfile.NamedTemporaryFile

        def broken_file(**kwargs):
            temporary = create(**kwargs)
            temporary.write(b"partial contents")
            temporary.write = fail
            return temporary

        monkeypatch.setattr(tempfile, "NamedTemporaryFile", broken_file)
    else:
        monkeypatch.setattr(os, failure, fail)

    with pytest.raises(OSError, match=failure):
        cache.put_bytes("prices", "QQQ", b"new value")
    assert list(directory.iterdir()) == [original]
    assert cache.get_bytes("prices", "QQQ", max_age_seconds=None) == b"previous value"


def test_status_write_preserves_format_and_survives_failed_sync(tmp_path, monkeypatch):
    path = tmp_path / "cache" / "daily-refresh.json"
    daily_refresh._write_status(path, {"day": datetime(2026, 12, 10).date()})
    expected = os.linesep.join(["{", '  "day": "2026-12-10"', "}"]).encode()
    assert path.read_bytes() == expected

    def fail_sync(fd):
        raise OSError("sync failed")

    monkeypatch.setattr(os, "fsync", fail_sync)
    with pytest.raises(OSError, match="sync failed"):
        daily_refresh._write_status(path, {"day": "changed"})
    assert path.read_bytes() == expected
    assert list(path.parent.iterdir()) == [path]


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


def test_sentiment_outage_is_reported_without_retrying_healthy_market_feeds(monkeypatch):
    spy = SimpleNamespace(id="spy", value=550)
    sentiment = SimpleNamespace(id="fear_greed", value=None)
    sector = SimpleNamespace(ticker="XLK", as_of="2026-12-10", day_pct=.5)
    market = SimpleNamespace(indicators=[spy, sentiment], sectors=[sector],
                             warnings=["CNN Fear & Greed: data unavailable from CNN."])
    monkeypatch.setattr(daily_refresh, "market_service", lambda: SimpleNamespace(snapshot=lambda: market))
    status = daily_refresh._market()
    assert status["ok"] and status["indicators"] == 1 and status["warnings"] == market.warnings
    sentiment.value = 0
    market.warnings = ["CNN Fear & Greed: source returned an older session."]
    assert daily_refresh._market()["ok"] and daily_refresh._market()["indicators"] == 2
    market.warnings.append("VXN: data unavailable.")
    assert not daily_refresh._market()["ok"]
    market.warnings.clear()
    spy.value = None
    assert not daily_refresh._market()["ok"]
    spy.value = 550
    sector.day_pct = None
    assert not daily_refresh._market()["ok"]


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
    monkeypatch.setattr(daily_refresh, "get_puts", lambda **_: snapshot)
    result = daily_refresh._puts()
    assert result["ok"] is ok
    assert result["vendor_ivs"] == int(not setup)
