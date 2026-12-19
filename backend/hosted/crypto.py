"""Daily UTC fallback for crypto history. Spot prices always come from Kraken."""

import gzip
import logging
import math
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from time import monotonic

from backend.hosted import snapshots
from backend.market.api import market_service
from backend.market.bitcoin import bitcoin
from backend.market.crypto_sentiment import _MAX_LAG, crypto_sentiment
from backend.market.indicators import RATINGS, MarketIndicator, MarketSnapshot

DAY = timedelta(days=1)
BTC_START = date(2014, 9, 17)
log = logging.getLogger(__name__)


def _completed(btc: MarketIndicator, day: date) -> MarketIndicator:
    rows = [row for row in btc.history if row.date < day]
    return btc.model_copy(update={
        "history": rows, "as_of": rows[-1].date if rows else None,
        "value": None, "change": None, "change_pct": None,
        "note": "Bitcoin quote unavailable. Only completed daily prices are shown.",
    })


def _valid(data: MarketSnapshot, day: date) -> bool:
    if data.as_of.date() != day or len(data.indicators) != 2:
        return False
    btc, score = data.indicators
    if (btc.id != "btc" or not btc.history or btc.as_of != day - DAY
            or any(x is not None for x in (btc.value, btc.change, btc.change_pct))
            or score.id != "crypto_fear_greed" or not score.history or score.as_of != day):
        return False
    for series in (btc, score):
        if series.as_of != series.history[-1].date or any(
            a.date >= b.date for a, b in zip(series.history, series.history[1:])
        ):
            return False
    return (
        all(p.low is not None and p.high is not None and p.open is not None and math.isfinite(p.high)
            and 0 < p.low <= p.open <= p.high and p.low <= p.value <= p.high for p in btc.history)
        and (score.value, score.rating) == (score.history[-1].value, score.history[-1].rating)
        and all(0 <= p.value <= 100 and p.rating in RATINGS for p in score.history)
    )


def _read(day: date) -> MarketSnapshot | None:
    data = snapshots._read_valid("crypto", snapshots._key("crypto", day))
    return data if isinstance(data, MarketSnapshot) and _valid(data, day) else None


def refresh_crypto() -> str:
    if not snapshots._configured():
        return "unconfigured"
    now = datetime.now(UTC)
    day = now.date()
    try:
        if _read(day):
            return "already_saved"
        cache = market_service().cache
        btc = _completed(bitcoin(cache, now=now), day)
        score = crypto_sentiment(cache, now=now)
        data = MarketSnapshot(as_of=now, indicators=[btc, score], sectors=[], warnings=[])
        if not _valid(data, day):
            return "incomplete"
        body = data.model_dump_json().encode()
        if len(body) > snapshots.MAX_BYTES:
            return "incomplete"
        try:
            snapshots._blobs.put(snapshots._key("crypto", day), gzip.compress(body, compresslevel=5))
        except Exception:
            if _read(day):
                return "already_saved"
            raise
        _recent.cache_clear()
        snapshots._prune("crypto")
        return "saved"
    except Exception as exc:
        log.warning("Crypto backup failed (%s)", type(exc).__name__)
        return "failed"


@lru_cache(maxsize=1)
def _recent(day: date, interval: int) -> MarketSnapshot | None:
    # Bound failed lookups across the preview and history routes. This also
    # respects Alternative.me's age limit if several publications were missed.
    try:
        for lag in range(_MAX_LAG.days + 1):
            data = _read(day - lag * DAY)
            if data:
                return data
    except Exception as exc:
        log.warning("Crypto fallback unavailable (%s)", type(exc).__name__)
    return None


def fallback(live: MarketIndicator) -> MarketIndicator:
    if not snapshots._configured():
        return live
    today = datetime.now(UTC).date()
    if live.id == "btc":
        if live.value is not None and live.as_of != today:
            live = _completed(live, today)
        rows = live.history
        # The current spot may be healthy while daily candles or the older
        # Yahoo archive are missing. Skip Blob entirely for a complete history.
        if (rows and rows[0].date <= BTC_START and live.as_of in (today - DAY, today)
                and len(rows) == (live.as_of - rows[0].date).days + 1):
            return live
    elif live.as_of == today:
        return live

    data = _recent(today, int(monotonic() // 300))
    if not data:
        return live
    saved, score = data.indicators
    if live.id == score.id:
        return score if live.as_of is None or score.as_of > live.as_of else live

    points = {p.date: p for p in saved.history}
    points.update((p.date, p) for p in live.history)
    if len(points) == len(live.history):
        return live
    history = [points[day] for day in sorted(points)]
    # Preserve only a currently fetched spot and its rolling 24-hour change.
    quote = live if live.as_of == today else saved
    return quote.model_copy(update={"history": history, "as_of": history[-1].date})
