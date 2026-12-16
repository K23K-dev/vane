"""UTC Bitcoin candles. Kraken covers recent trades, Yahoo supplies the older archive."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import UTC, datetime
from threading import Lock
from typing import NamedTuple

import httpx

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.indicators import MarketIndicator, Observation

KRAKEN = "https://api.kraken.com/0/public/OHLC"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD"
DAY = 86_400
STEP = 300
_lock = Lock()


class _Bar(NamedTuple):
    open: float
    high: float
    low: float
    close: float


def _download(feed: str, midnight: int):
    client = market_client.get()
    if feed == "archive":
        payload = client.get(
            YAHOO, params={"period1": 0, "period2": midnight, "interval": "1d"}, timeout=5,
        ).raise_for_status().json()
        result = payload["chart"]["result"][0]
        meta = result["meta"]
        if (meta["symbol"], meta["currency"], meta["dataGranularity"]) != ("BTC-USD", "USD", "1d"):
            raise ValueError("Unexpected Bitcoin archive")
        quote = result["indicators"]["quote"][0]
        return zip(result["timestamp"], quote["open"], quote["high"], quote["low"], quote["close"], strict=True)

    payload = client.get(
        KRAKEN, params={"pair": "XBTUSD", "interval": 5 if feed == "recent" else 1440}, timeout=5,
    ).raise_for_status().json()
    if payload["error"]:
        raise ValueError("Kraken rejected OHLC request")
    return payload["result"]["XXBTZUSD"]


def _bars(rows, step: int, end: int) -> dict[int, _Bar]:
    bars = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        stamp = row[0]
        if type(stamp) is not int or not 0 < stamp <= end or stamp % step:
            continue
        try:
            if any(type(x) not in (float, int, str) for x in row[1:5]):
                continue
            bar = _Bar(*map(float, row[1:5]))
        except (ValueError, OverflowError):
            continue
        if (0 < bar.low <= bar.open <= bar.high and bar.low <= bar.close <= bar.high
                and math.isfinite(bar.high)):
            bars[stamp] = bar
    return bars


def _feed(cache: DiskCache, feed: str, now: int) -> dict[int, _Bar]:
    midnight = now - now % DAY
    live = feed == "recent"
    # Never save an in-progress daily candle as a completed close.
    step, end = (STEP, now) if live else (DAY, midnight - DAY)
    entry = cache.get_json("bitcoin", feed, max_age_seconds=60 if live else 7 * DAY)
    saved = {}
    if isinstance(entry, dict) and type(entry.get("at")) is int and isinstance(entry.get("rows"), list):
        fetched = entry["at"]
        if fetched <= now and (not live or now - fetched < 60):
            saved = _bars(entry["rows"], step, end)
            if saved and fetched >= midnight and (not live or max(saved) == now - now % STEP):
                return saved
    try:
        bars = _bars(_download(feed, midnight), step, end)
        if not bars or (live and max(bars) != now - now % STEP):
            raise ValueError("Missing current Bitcoin candle")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return {} if live else saved

    if not live:
        # Preserve earlier complete candles in case a provider truncates its response.
        bars = saved | bars
    with suppress(OSError):
        cache.put_json("bitcoin", feed, {"at": now, "rows": [(t, *bar) for t, bar in bars.items()]})
    return bars


def bitcoin(cache: DiskCache, *, now: datetime | None = None) -> MarketIndicator:
    with _lock, ThreadPoolExecutor(max_workers=3) as pool:
        timestamp = int((now or datetime.now(UTC)).timestamp())
        archive, daily, recent = pool.map(
            lambda feed: _feed(cache, feed, timestamp), ("archive", "daily", "recent"),
        )

    midnight = timestamp - timestamp % DAY
    latest = timestamp - timestamp % STEP
    # Kraken supplies 60 hours of five-minute bars. Rebuild today's evolving candle
    # on every quote and fill yesterday only if the finalized daily feed is missing it.
    for day in (midnight - DAY, midnight):
        if day in daily:
            continue
        stamps = range(day, min(day + DAY, latest + STEP), STEP)
        if all(t in recent for t in stamps):
            daily[day] = _Bar(
                recent[day].open, max(recent[t].high for t in stamps),
                min(recent[t].low for t in stamps), recent[stamps[-1]].close,
            )

    history = [
        Observation(date=datetime.fromtimestamp(stamp, UTC).date(), value=bar.close,
                    open=bar.open, high=bar.high, low=bar.low)
        for stamp, bar in sorted((archive | daily).items())
    ]
    price = recent[latest].close if latest in recent else None
    if price is not None and midnight not in daily:
        # A gap in intraday data makes the range unknowable, but the spot is valid.
        history.append(Observation(date=datetime.fromtimestamp(midnight, UTC).date(), value=price))
    previous = recent.get(latest - DAY)
    baseline = None
    if previous:
        # Approximate the rolling comparison by the closest five-minute boundary.
        baseline = previous.open if timestamp - latest < STEP / 2 else previous.close
    change = change_pct = None
    if price is not None and baseline is not None:
        change = round(price - baseline, 6)
        change_pct = round((price / baseline - 1) * 100, 5)
    source = "Kraken + Yahoo Finance" if archive else "Kraken"
    source_url = "https://www.kraken.com/prices/bitcoin"
    if archive and not daily and price is None:
        source, source_url = "Yahoo Finance", "https://finance.yahoo.com/quote/BTC-USD/history/"
    return MarketIndicator(
        id="btc", label="Bitcoin · BTC/USD", unit="usd", value=price,
        as_of=history[-1].date if history else None,
        change=change, change_pct=change_pct,
        history=history, source=source, source_url=source_url,
        note="Daily candles use UTC. Today's candle is provisional." if price is not None
        else "Bitcoin quote unavailable. Only completed daily prices are shown.",
    )
