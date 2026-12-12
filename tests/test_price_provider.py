from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd

from quantdesk.cache import DiskCache
from quantdesk.prices.yahoo import YahooPriceProvider


def test_yahoo_download_uses_either_max_or_explicit_dates(monkeypatch) -> None:
    instrument = SimpleNamespace(history=lambda **kwargs: kwargs)
    monkeypatch.setattr("quantdesk.prices.yahoo.yf.Ticker", lambda _: instrument)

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
