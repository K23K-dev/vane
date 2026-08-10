from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf

from quantdesk.cache import DiskCache
from quantdesk.errors import UpstreamDataError
from quantdesk.models import PriceBar
from quantdesk.prices.base import ChartRange, PriceHistoryResult


class YahooPriceProvider:
    """Replaceable checkpoint price adapter backed by Yahoo through yfinance."""

    source_name = "Yahoo Finance via yfinance (auto-adjusted daily OHLCV)"
    marker_context_days = 10

    def __init__(self, cache: DiskCache, *, cache_seconds: int = 14_400) -> None:
        self.cache = cache
        self.cache_seconds = cache_seconds

    def history(self, ticker: str, chart_range: ChartRange) -> PriceHistoryResult:
        normalized = ticker.strip().upper()
        key = f"v2:{normalized}:{chart_range}"
        cached = self.cache.get_json(
            "prices-yahoo", key, max_age_seconds=self.cache_seconds
        )
        if isinstance(cached, dict):
            try:
                bars = tuple(PriceBar.model_validate(row) for row in cached["bars"])
                context_bars = tuple(
                    PriceBar.model_validate(row)
                    for row in cached.get("context_bars", ())
                )
                return PriceHistoryResult(
                    bars=bars,
                    source=self.source_name,
                    currency=str(cached.get("currency") or "USD"),
                    context_bars=context_bars,
                    warnings=tuple(cached.get("warnings") or ()),
                )
            except (KeyError, TypeError, ValueError):
                pass

        try:
            frame = self._download(normalized, chart_range)
        except Exception as exc:
            raise UpstreamDataError(
                f"Price history is unavailable for {normalized} from Yahoo Finance"
            ) from exc

        downloaded_bars: list[PriceBar] = []
        for index, row in frame.iterrows():
            try:
                session_date = (
                    index.date()
                    if hasattr(index, "date")
                    else date.fromisoformat(str(index)[:10])
                )
                values = {
                    "open": float(row["Open"]),
                    "high": float(row["High"]),
                    "low": float(row["Low"]),
                    "close": float(row["Close"]),
                }
                if not all(math.isfinite(value) for value in values.values()):
                    continue
                volume_value = row.get("Volume", 0)
                volume = (
                    max(0, int(volume_value))
                    if volume_value is not None and math.isfinite(float(volume_value))
                    else 0
                )
                if values["low"] > values["high"]:
                    continue
                downloaded_bars.append(
                    PriceBar(date=session_date, volume=volume, **values)
                )
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        downloaded_bars.sort(key=lambda bar: bar.date)
        range_start = self._range_start(chart_range)
        if range_start is None:
            bars = downloaded_bars
            context_bars: list[PriceBar] = []
        else:
            bars = [bar for bar in downloaded_bars if bar.date >= range_start]
            context_bars = [bar for bar in downloaded_bars if bar.date < range_start]
        warnings: list[str] = []
        if not bars:
            warnings.append(f"No daily price history was returned for {normalized}.")

        # yfinance does not guarantee quote metadata availability. The checkpoint
        # universe is U.S. SEC-listed securities, so USD is the explicit fallback.
        currency = "USD"
        payload = {
            "ticker": normalized,
            "range": chart_range,
            "currency": currency,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "warnings": warnings,
            "bars": [bar.model_dump(mode="json") for bar in bars],
            "context_bars": [bar.model_dump(mode="json") for bar in context_bars],
        }
        self.cache.put_json("prices-yahoo", key, payload)
        return PriceHistoryResult(
            bars=tuple(bars),
            source=self.source_name,
            currency=currency,
            context_bars=tuple(context_bars),
            warnings=tuple(warnings),
        )

    @staticmethod
    def _download(ticker: str, chart_range: ChartRange) -> Any:
        instrument = yf.Ticker(ticker)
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
        if chart_range == "max":
            return instrument.history(period="max", **common)

        today = date.today()
        range_start = YahooPriceProvider._range_start(chart_range)
        if range_start is None:
            raise ValueError("A finite chart range is required for a start-date query")
        start = range_start - timedelta(days=YahooPriceProvider.marker_context_days)
        return instrument.history(
            start=start.isoformat(),
            end=(today + timedelta(days=1)).isoformat(),
            **common,
        )

    @staticmethod
    def _range_start(chart_range: ChartRange) -> date | None:
        if chart_range == "max":
            return None
        years = {"1y": 1, "3y": 3, "5y": 5}[chart_range]
        today = date.today()
        try:
            return today.replace(year=today.year - years)
        except ValueError:
            return today.replace(month=2, day=28, year=today.year - years)
