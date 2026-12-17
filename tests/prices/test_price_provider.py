from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from backend.cache import DiskCache
from backend.prices.yahoo import YahooPriceProvider


def test_yahoo_download_uses_either_max_or_explicit_dates(monkeypatch) -> None:
    instrument = SimpleNamespace(history=lambda **kwargs: kwargs)
    monkeypatch.setattr("backend.prices.yahoo.yf.Ticker", lambda _: instrument)

    full = YahooPriceProvider._download("EXMP", "max")
    assert full["period"] == "max" and "start" not in full and "end" not in full

    bounded = YahooPriceProvider._download("EXMP", "3y")
    assert "period" not in bounded
    assert bounded["start"] == YahooPriceProvider._range_start("3y").isoformat()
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
    monkeypatch.setattr(provider, "_download", lambda *args: frame)

    result = provider.history("EXMP", "1y")

    assert [bar.date for bar in result.bars] == dates[1:]

    monkeypatch.setattr(
        provider,
        "_download",
        lambda *args: (_ for _ in ()).throw(AssertionError("cache was not used")),
    )
    cached = provider.history("EXMP", "1y")
    assert cached.bars == result.bars


@pytest.mark.parametrize(
    ("cutoff", "expected_close"),
    [
        (datetime(2026, 7, 6, 20, 15, tzinfo=UTC), 99.0),  # Monday, EDT
        (datetime(2026, 12, 7, 21, 15, tzinfo=UTC), 99.0),  # Monday, EST
        (datetime(2026, 12, 6, 21, 15, tzinfo=UTC), 105.0),  # Sunday
    ],
)
def test_yahoo_cache_refreshes_once_at_weekday_close(
    tmp_path, monkeypatch, cutoff, expected_close
) -> None:
    now = cutoff - timedelta(minutes=30)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return now.astimezone(tz)

    monkeypatch.setattr("backend.prices.yahoo.datetime", Clock)
    provider = YahooPriceProvider(DiskCache(tmp_path))
    frame = pd.DataFrame(
        {"Open": [100.0], "High": [105.0], "Low": [98.0], "Close": [105.0]},
        index=[cutoff.date()],
    )
    download = Mock(side_effect=[frame, frame.assign(Close=99.0)])
    monkeypatch.setattr(provider, "_download", download)

    assert provider.history("EXMP", "max").bars[-1].close == 105.0
    now = cutoff - timedelta(seconds=1)
    assert provider.history("EXMP", "max").bars[-1].close == 105.0
    download.assert_called_once()

    now = cutoff
    assert provider.history("EXMP", "max").bars[-1].close == expected_close
    now += timedelta(minutes=30)
    assert provider.history("EXMP", "max").bars[-1].close == expected_close
    assert download.call_count == (2 if cutoff.weekday() < 5 else 1)
