"""Update each listing's daily bars without re-downloading two years every close."""
from __future__ import annotations

import json
import logging
import sqlite3
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta

from backend.cache import DiskCache
from backend.market.indicators import valid_ohlc, valid_price
from backend.market.sessions import EASTERN
from backend.market.venues import VENUES
from .feeds import DailyPrices, parse_chart

log = logging.getLogger(__name__)
DATABASE = "screener-bars-v1.sqlite3"
# Current and prior 252-session windows require 254 consecutive closes. A
# shorter tail is useful today, but cannot certify a complete rolling seed.
MIN_SEED = 254


def throttled(exc):
    return (getattr(exc, "status_code", None) == 429
            or getattr(getattr(exc, "response", None), "status_code", None) == 429
            or type(exc).__name__ == "YFRateLimitError")


def _read(cache, asset, symbol, venue, days):
    path = cache.root / DATABASE
    try:
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path, timeout=0.5)) as db:
            record = db.execute("""
                SELECT session, seeded, bars FROM prices WHERE asset=? AND symbol=? AND venue=?
            """, (asset, symbol, venue)).fetchone()
        if not record:
            return None
        session, seeded, payload = record
        last = date.fromisoformat(session)
        # Allow missed sessions, but keep enough overlap to check the price basis.
        # Periodic full refreshes pick up old provider corrections.
        if not (days[-11] <= last < days[-1] and
                days[-1] - timedelta(days=30) < date.fromisoformat(seeded) <= last):
            return None
        bars = json.loads(zlib.decompress(payload))
        if len(bars) < MIN_SEED:
            return None  # Older caches accepted truncated seeds.
        end = days.index(last) + 1
        if [date.fromisoformat(row[0]) for row in bars] != days[end - len(bars):end]:
            return None
        for _, o, h, low, c, v, adj in bars:
            if not (valid_ohlc(o, h, low, c) and valid_price(adj)
                    and (v is None or type(v) is int and v >= 0)):
                return None
        return seeded, bars
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, zlib.error):
        log.debug("Could not read rolling price history", exc_info=True)
        return None


def _save(cache, asset, symbol, venue, seeded, chart):
    # Never turn an incomplete provider response into a permanent gap. Keep
    # adjusted and raw prices separate even when their values coincide.
    if len(chart.dates) < MIN_SEED or chart.adjusted.keys() != set(chart.dates):
        return
    bars = [(day.isoformat(), o, h, low, c, v, chart.adjusted[day])
            for day, o, h, low, c, v in zip(chart.dates, chart.opens, chart.highs,
                                             chart.lows, chart.closes, chart.volumes, strict=True)]
    payload = zlib.compress(json.dumps(bars, separators=(",", ":")).encode(), level=1)
    try:
        cache.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache.root / DATABASE, timeout=1)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS prices (
                asset TEXT, symbol TEXT, venue TEXT, session TEXT, seeded TEXT, bars BLOB NOT NULL,
                PRIMARY KEY(asset, symbol)) WITHOUT ROWID""")
            db.execute("""INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset, symbol) DO UPDATE SET venue=excluded.venue, session=excluded.session,
                seeded=excluded.seeded, bars=excluded.bars WHERE excluded.session >= prices.session""",
                       (asset, symbol, venue, bars[-1][0], seeded, payload))
    except (OSError, sqlite3.Error):
        log.debug("Could not save rolling price history", exc_info=True)


def _extend(bars, chart, events):
    """Replace the overlap with fresh bars. Reload on corporate actions or a different basis."""
    if not bars or not chart.dates or chart.adjusted.keys() != set(chart.dates):
        return False
    last = date.fromisoformat(bars[-1][0])
    if any(datetime.fromtimestamp(event["date"], EASTERN).date() > last
           for group in events.values() for event in group.values()):
        return False
    overlap = sum(d <= last for d in chart.dates)
    if overlap < 3 or overlap > len(bars):
        return False
    for i, (stamp, _, _, _, close, _, adjusted) in enumerate(bars[-overlap:]):
        day = chart.dates[i]
        if stamp != day.isoformat() or close != chart.closes[i] or adjusted != chart.adjusted[day]:
            return False
    cutoff = chart.dates[-1] - relativedelta(years=2)
    prefix = [row for row in bars[:-overlap] if date.fromisoformat(row[0]) > cutoff]
    chart.dates[:0] = [date.fromisoformat(row[0]) for row in prefix]
    for index, values in enumerate((chart.opens, chart.highs, chart.lows, chart.closes, chart.volumes), 1):
        values[:0] = [row[index] for row in prefix]
    for day, row in zip(chart.dates, prefix):
        chart.adjusted[day] = row[6]
    return True


def daily_chart(cache: DiskCache, asset: str, symbol: str, venue: str, price: float | None,
                days: list[date], now: datetime, deadline: float) -> DailyPrices:
    from .api import _fetch

    def fetch(window):
        result = _fetch(f"v8/finance/chart/{symbol}", "chart", deadline, range=window,
                        interval="1d", includeAdjustedClose="true", events="div,splits,capitalGains")
        if result["meta"].get("exchangeName") not in VENUES.get(venue, set()):
            raise ValueError("Unmatched chart venue")
        chart = parse_chart(result, symbol, "ETF" if asset == "etf" else "EQUITY", days, now)
        raw = chart.closes[-1] if chart.closes else chart.price
        if price is not None and abs(raw - price) > max(0.0001 if chart.closes else 0.005, price * 0.00001):
            raise ValueError("Chart close differs from snapshot")
        return chart, result.get("events", {})

    saved = _read(cache, asset, symbol, venue, days)
    if saved:
        seeded, bars = saved
        try:
            chart, events = fetch("1mo")
            if _extend(bars, chart, events):
                _save(cache, asset, symbol, venue, seeded, chart)
                return chart
        except (ValueError, TypeError, IndexError, KeyError, OverflowError, AttributeError) as exc:
            if throttled(exc):
                raise
            log.debug("Could not verify overlapping prices", exc_info=True)
    chart, _ = fetch("2y")
    _save(cache, asset, symbol, venue, days[-1].isoformat(), chart)
    return chart
