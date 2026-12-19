from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from backend.cache import DiskCache
from backend.prices.yahoo import YahooPriceProvider


def test_yahoo_download_uses_either_max_or_explicit_dates(tmp_path, monkeypatch) -> None:
    provider = YahooPriceProvider(DiskCache(tmp_path))
    instrument = SimpleNamespace(history=Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda _: instrument)

    provider.history("EXMP", "max")
    full = instrument.history.call_args.kwargs
    assert full["period"] == "max" and "start" not in full and "end" not in full

    provider.history("EXMP", "3y")
    bounded = instrument.history.call_args.kwargs
    assert "period" not in bounded
    assert bounded["start"] == provider._range_start("3y").isoformat()
    assert bounded["end"] == (date.today() + timedelta(days=1)).isoformat()


def test_yahoo_provider_returns_and_caches_only_sessions_in_range(
    tmp_path, monkeypatch
) -> None:
    provider = YahooPriceProvider(DiskCache(tmp_path))
    range_start = provider._range_start("1y")
    assert range_start is not None
    dates = [
        range_start - timedelta(days=1),
        range_start,
        range_start + timedelta(days=1),
    ]
    frame = pd.DataFrame(
        {
            "Open": [99.0, 100.0, 101.0],
            "High": [101.0, 102.0, 103.0],
            "Low": [98.0, 99.0, 100.0],
            "Close": [100.0, 101.0, 102.0],
            "Volume": [1000, 1100, 1200],
        },
        index=pd.to_datetime(dates),
    )
    # Skip invalid prices without losing valid sessions or trusting feed order.
    frame.loc[pd.Timestamp(dates[-1] + timedelta(days=1))] = [101, 100, 102, 101, 0]
    frame.loc[pd.Timestamp(dates[-1] + timedelta(days=2))] = [101, 102, 100, float("nan"), 0]
    download = Mock(return_value=frame.iloc[::-1])
    monkeypatch.setattr(provider, "_download", download)

    result = provider.history("EXMP", "1y")

    assert [bar.date for bar in result.bars] == dates[1:]

    assert provider.history("EXMP", "1y") == result
    download.assert_called_once()


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        instant: datetime

        @classmethod
        def now(cls, tz=UTC):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr("backend.prices.yahoo.datetime", Clock)
    return Clock


def candle(day):
    return pd.DataFrame(
        {"Open": [100.0], "High": [105.0], "Low": [98.0], "Close": [105.0]},
        index=[day],
    )


@pytest.mark.parametrize(
    ("cutoff", "expected_close"),
    [
        (datetime(2026, 7, 6, 20, 15, tzinfo=UTC), 99.0),  # Monday, EDT
        (datetime(2026, 12, 7, 21, 15, tzinfo=UTC), 99.0),  # Monday, EST
        (datetime(2026, 12, 6, 21, 15, tzinfo=UTC), 105.0),  # Sunday
    ],
)
def test_yahoo_cache_refreshes_once_at_weekday_close(
    tmp_path, monkeypatch, cutoff, expected_close, clock
) -> None:
    clock.instant = cutoff - timedelta(minutes=30)
    provider = YahooPriceProvider(DiskCache(tmp_path))
    frame = candle(cutoff.date())
    download = Mock(side_effect=[frame, frame.assign(Close=99.0)])
    monkeypatch.setattr(provider, "_download", download)

    assert provider.history("EXMP", "max").bars[-1].close == 105.0
    clock.instant = cutoff - timedelta(seconds=1)
    assert provider.history("EXMP", "max").bars[-1].close == 105.0
    download.assert_called_once()

    clock.instant = cutoff
    assert provider.history("EXMP", "max").bars[-1].close == expected_close
    clock.instant += timedelta(minutes=30)
    assert provider.history("EXMP", "max").bars[-1].close == expected_close
    assert download.call_count == (2 if cutoff.weekday() < 5 else 1)


def test_late_close_retries_then_caches_after_short_session(tmp_path, monkeypatch, clock):
    # Friday after Thanksgiving closes at 13:00 Eastern.
    cutoff = datetime(2026, 11, 27, 18, 15, tzinfo=UTC)
    clock.instant = cutoff - timedelta(minutes=30)
    provider = YahooPriceProvider(DiskCache(tmp_path))
    frame = candle(cutoff.date())
    late = candle(date(2026, 11, 25))
    download = Mock(side_effect=[frame, late, frame.assign(Close=99.0)])
    monkeypatch.setattr(provider, "_download", download)

    assert provider.history("EXMP", "max").bars[-1].close == 105.0
    clock.instant = cutoff
    assert provider.history("EXMP", "max").bars[-1].date == date(2026, 11, 25)
    clock.instant += timedelta(minutes=4)
    assert provider.history("EXMP", "max").bars[-1].date == date(2026, 11, 25)
    clock.instant += timedelta(minutes=1)
    assert provider.history("EXMP", "max").bars[-1].close == 99.0
    clock.instant += timedelta(minutes=5)
    assert provider.history("EXMP", "max").bars[-1].close == 99.0
    assert download.call_count == 3


@pytest.mark.parametrize("last", [None, date(2026, 8, 14)])
def test_no_rapid_retries_for_empty_or_long_inactive_tickers(tmp_path, monkeypatch, last, clock):
    clock.instant = datetime(2026, 12, 7, 21, 15, tzinfo=UTC)
    provider = YahooPriceProvider(DiskCache(tmp_path))
    download = Mock(return_value=candle(last) if last else pd.DataFrame())
    monkeypatch.setattr(provider, "_download", download)
    result = provider.history("EXMP", "max")
    assert bool(result.warnings) == (last is None)
    clock.instant += timedelta(minutes=30)
    assert provider.history("EXMP", "max") == result
    download.assert_called_once()
