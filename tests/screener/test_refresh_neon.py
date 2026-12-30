"""Exercise the local scheduling gate without connecting to a database or provider."""
import logging
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import refresh_neon as job


@pytest.fixture
def sync(monkeypatch):
    fake = Mock()
    monkeypatch.setitem(sys.modules, "backend.screener.neon_store", SimpleNamespace(sync_market=fake))
    return fake


def result(stamp="2026-12-29", **changes):
    return {"as_of": stamp, "stocks": 5900, "etfs": 5300, "updated": True, **changes}


@pytest.mark.parametrize("local", [
    "2026-12-29T09:30", "2026-12-29T13:20", "2026-12-29T16:05",
    "2026-12-29T16:19:59", "2026-11-27T12:45", "2026-11-27T13:19:59",
])
def test_open_and_settling_sessions_skip_all_io(sync, tmp_path, local):
    cache = DiskCache(tmp_path / "cache")
    now = datetime.fromisoformat(local).replace(tzinfo=EASTERN)
    assert job.refresh(cache, now) is None
    sync.assert_not_called()
    assert not cache.root.exists()


@pytest.mark.parametrize(("utc", "session"), [
    ("2026-12-29T21:20Z", "2026-12-29"),  # Standard time
    ("2026-07-13T20:20Z", "2026-07-13"),  # Daylight time
    ("2026-11-27T18:20Z", "2026-11-27"),  # Early close
    ("2026-12-25T18:20Z", "2026-12-24"),  # Holiday sign-in after a missed close
    ("2026-11-01T18:20Z", "2026-10-30"),  # DST weekend
    ("2026-03-09T12:20Z", "2026-03-06"),  # Pre-open sign-in
])
def test_catchup_and_existing_remote_snapshot_are_durable(sync, tmp_path, utc, session):
    now = datetime.fromisoformat(utc)
    cache = DiskCache(tmp_path)
    sync.return_value = result(session, updated=False)
    assert job.refresh(cache, now) == sync.return_value
    assert job.refresh(DiskCache(tmp_path), now) is None
    sync.assert_called_once_with(cache, now.astimezone(EASTERN), force=False)


def test_new_session_and_manual_force_bypass_old_success(sync, tmp_path):
    cache = DiskCache(tmp_path)
    open_market = datetime(2026, 12, 29, 13, 20, tzinfo=EASTERN)
    sync.side_effect = [result("2026-12-28"), result(), result()]
    assert job.refresh(cache, open_market, force=True)["as_of"] == "2026-12-28"
    close = open_market.replace(hour=16)
    assert job.refresh(cache, close)["as_of"] == "2026-12-29"
    assert job.refresh(cache, close.replace(hour=18)) is None
    assert job.refresh(cache, close, force=True)["updated"]
    assert [call.kwargs["force"] for call in sync.call_args_list] == [True, False, True]


@pytest.mark.parametrize("incomplete", [result("2026-12-28"), result(stocks=0), result(etfs=0)])
def test_incomplete_sync_does_not_block_evening_retry(sync, tmp_path, incomplete):
    cache = DiskCache(tmp_path)
    now = datetime(2026, 12, 29, 16, 20, tzinfo=EASTERN)
    sync.side_effect = [incomplete, result()]
    with pytest.raises(ValueError):
        job.refresh(cache, now)
    assert job.refresh(cache, now.replace(hour=18)) == result()


def test_concurrent_invocation_skips_without_a_second_connection(sync, tmp_path):
    def overlap(cache, now, **kwargs):
        assert job.refresh(DiskCache(cache.root), now, force=True) is None
        return result()

    sync.side_effect = overlap
    assert job.refresh(DiskCache(tmp_path), datetime(2026, 12, 29, 18, 20, tzinfo=EASTERN)) == result()
    assert sync.call_count == 1


def test_cli_sanitizes_failures_and_uses_application_cache(sync, tmp_path, monkeypatch, capsys):
    def fail(*args, **kwargs):
        logging.warning("sensitive provider URL")
        raise RuntimeError("sensitive connection details")

    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(job, "datetime", Mock(now=Mock(return_value=datetime(2026, 12, 29, 16, 20, tzinfo=EASTERN))))
    sync.side_effect = fail
    assert job.main(["--force"]) == 1
    output = capsys.readouterr()
    assert "failed" in output.err and "sensitive" not in output.err and not output.out
    assert sync.call_args.args[0].root == tmp_path and sync.call_args.kwargs["force"]
    sync.side_effect = None
    sync.return_value = result()
    assert job.main([]) == 0
    assert "5900 stocks and 5300 ETFs" in capsys.readouterr().out


@pytest.mark.parametrize(("timestamp", "due"), [
    ("2026-12-25T18:20", False), ("2026-12-29T13:20", False),
    ("2026-12-29T16:19", False), ("2026-12-29T16:20", True),
    ("2026-11-27T13:20", True), ("2026-07-13T22:47", True),
])
def test_hosted_schedule_resumes_histories_for_already_published_session(
        sync, tmp_path, monkeypatch, timestamp, due):
    from backend.screener import warm_history

    now = datetime.fromisoformat(timestamp).replace(tzinfo=EASTERN)
    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(job, "datetime", Mock(now=Mock(return_value=now)))
    warm = Mock(return_value={"stock": 6, "etf": 3, "reason": "complete"})
    monkeypatch.setattr(warm_history, "warm_history", warm)
    sync.return_value = result(str(now.date()), updated=False)
    assert job.main(["--scheduled", "--warm-seconds", "600"]) == 0
    assert sync.call_count == int(due)
    assert warm.call_count == int(due)
    if due:
        # A local successful refresh is also a valid starting point for resuming.
        assert job.main(["--scheduled", "--warm-seconds", "600"]) == 0
        assert warm.call_count == 2 and sync.call_count == 1


@pytest.mark.parametrize(("timestamp", "due"), [
    ("2026-12-30T02:47", True),    # Wednesday after Tuesday
    ("2026-11-28T02:47", True),    # Saturday after an early close
    ("2026-12-26T02:47", False),   # Saturday after a market holiday
    ("2026-12-28T02:47", False),   # Monday morning
    ("2026-12-30T09:30", False),   # Market already open
])
def test_overnight_schedule_only_resumes_yesterdays_session(sync, tmp_path, monkeypatch, timestamp, due):
    from backend.screener import warm_history

    now = datetime.fromisoformat(timestamp).replace(tzinfo=EASTERN)
    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(job, "datetime", Mock(now=Mock(return_value=now)))
    warm = Mock(return_value={"stock": 0, "etf": 0, "reason": "complete"})
    monkeypatch.setattr(warm_history, "warm_history", warm)
    assert job.main(["--scheduled", "--warm-seconds", "2700"]) == 0
    sync.assert_not_called()
    assert warm.call_count == int(due)
    if due:
        assert warm.call_args.args[1] == now
        assert warm.call_args.kwargs == {"seconds": 2700}
