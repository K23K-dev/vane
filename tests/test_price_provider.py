from __future__ import annotations

from datetime import timedelta

import pandas as pd

from quantdesk.cache import DiskCache
from quantdesk.prices.yahoo import YahooPriceProvider


def test_yahoo_provider_keeps_boundary_sessions_as_hidden_context(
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

    assert [bar.date for bar in result.context_bars] == [dates[0]]
    assert [bar.date for bar in result.bars] == dates[1:]

    monkeypatch.setattr(
        provider,
        "_download",
        lambda *args: (_ for _ in ()).throw(AssertionError("cache was not used")),
    )
    cached = provider.history("EXMP", "1y")
    assert cached.context_bars == result.context_bars
    assert cached.bars == result.bars
