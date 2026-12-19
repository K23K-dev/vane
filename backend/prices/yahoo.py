from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from dateutil.relativedelta import relativedelta
from pydantic import AwareDatetime, BaseModel, ValidationError

from backend.cache import DiskCache
from backend.errors import UpstreamDataError
from backend.prices.models import ChartRange, PriceBar, PriceHistoryResult
from backend.prices.service import chart_schedule

if TYPE_CHECKING:
    from pandas import DataFrame


class _CachedPrices(BaseModel):
    fetched_at: AwareDatetime
    bars: tuple[PriceBar, ...]


class YahooPriceProvider:
    """Adjusted daily prices from Yahoo Finance."""

    source_name = "Yahoo Finance via yfinance (auto-adjusted daily OHLCV)"

    def __init__(self, cache: DiskCache, *, cache_seconds: int = 14_400) -> None:
        self.cache = cache
        self.cache_seconds = cache_seconds

    def history(self, ticker: str, chart_range: ChartRange) -> PriceHistoryResult:
        normalized = ticker.strip().upper()
        key = f"v2:{normalized}:{chart_range}"
        # A download started before the cutoff may contain an unfinished daily bar.
        requested_at = datetime.now(UTC)
        bars = self._cached_bars(key, requested_at)
        if bars is None:
            bars = self._daily_bars(normalized, chart_range)
            saved = _CachedPrices(fetched_at=requested_at, bars=bars)
            self.cache.put_bytes("prices-yahoo", key, saved.model_dump_json().encode())
        warnings = () if bars else (f"No daily price history was returned for {normalized}.",)
        return PriceHistoryResult(bars=bars, source=self.source_name, currency="USD", warnings=warnings)

    def _cached_bars(self, key: str, now: datetime) -> tuple[PriceBar, ...] | None:
        raw = self.cache.get_bytes("prices-yahoo", key, max_age_seconds=self.cache_seconds)
        if raw is None:
            return None
        try:
            cached = _CachedPrices.model_validate_json(raw)
        except ValidationError:
            return None
        through = cached.bars[-1].date if cached.bars else None
        _, refresh = chart_schedule(cached.fetched_at, through)
        return cached.bars if now < refresh else None

    def _daily_bars(self, ticker: str, chart_range: ChartRange) -> tuple[PriceBar, ...]:
        range_start = self._range_start(chart_range)
        try:
            frame = self._download(ticker, range_start)
        except Exception as exc:
            raise UpstreamDataError(
                f"Price history is unavailable for {ticker} from Yahoo Finance"
            ) from exc

        bars: list[PriceBar] = []
        for row in frame.itertuples():
            try:
                index = row.Index
                session_date = index.date() if hasattr(index, "date") else date.fromisoformat(str(index)[:10])
                if range_start and session_date < range_start:
                    continue
                volume = getattr(row, "Volume", None)
                bar = PriceBar(
                    date=session_date,
                    open=row.Open, high=row.High, low=row.Low, close=row.Close,
                    volume=max(0, int(volume)) if volume is not None and math.isfinite(float(volume)) else 0,
                )
                if bar.low <= bar.high:
                    bars.append(bar)
            except (AttributeError, TypeError, ValueError, OverflowError):
                continue
        bars.sort(key=lambda bar: bar.date)
        return tuple(bars)

    @staticmethod
    def _download(ticker: str, range_start: date | None) -> DataFrame:
        from backend.yahoo_client import Ticker

        instrument = Ticker(ticker)
        common = {
            "interval": "1d",
            "auto_adjust": True,
            "actions": False,
            # yfinance's optional repair pass mutates a read-only NumPy view on
            # some supported pandas/NumPy combinations. The upstream daily bars
            # are used as reported and basic OHLC invariants are checked below.
            "repair": False,
            "timeout": 20,
            "raise_errors": True,
        }
        if range_start is None:
            return instrument.history(period="max", **common)

        return instrument.history(
            start=range_start.isoformat(),
            end=(date.today() + timedelta(days=1)).isoformat(),
            **common,
        )

    @staticmethod
    def _range_start(chart_range: ChartRange) -> date | None:
        if chart_range == "max":
            return None
        years = {"1y": 1, "3y": 3, "5y": 5}[chart_range]
        return date.today() - relativedelta(years=years)
