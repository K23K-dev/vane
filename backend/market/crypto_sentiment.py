"""Alternative.me's daily Crypto Fear & Greed Index, independent of US sessions."""

from datetime import UTC, date, datetime, timedelta
from threading import Lock

import httpx

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.indicators import RATINGS, MarketIndicator, Observation

FEED = "https://api.alternative.me/fng/?limit=0"
_FIRST_READING = date(2018, 2, 1)
_CACHE_KEY = "v1:crypto_fear_greed"
_MAX_LAG = timedelta(days=2)
_lock = Lock()


def _readings(rows: object, today: date) -> dict[date, dict]:
    readings = {}
    if not isinstance(rows, list):
        return readings
    for row in rows:
        try:
            stamp, score, rating = row["timestamp"], row["value"], row["value_classification"]
            if not isinstance(rating, str) or isinstance(score, bool) or type(stamp) not in (int, str):
                continue
            day = datetime.fromtimestamp(int(stamp), UTC).date()
            score, rating = float(score), rating.strip().lower()
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if _FIRST_READING <= day <= today and 0 <= score <= 100 and rating in RATINGS:
            readings[day] = {"timestamp": stamp, "value": score, "value_classification": rating}
    return readings


def _download(today: date) -> dict[date, dict]:
    response = market_client.get().get(FEED, timeout=5)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        return {}
    metadata = payload.get("metadata", {})
    if not isinstance(metadata, dict) or metadata.get("error"):
        return {}
    return _readings(payload.get("data"), today)


def _history(cache: DiskCache, today: date) -> list[Observation]:
    saved = cache.get_json("market", _CACHE_KEY, max_age_seconds=3 * 86400)
    rows = _readings(saved, today)
    # Refresh at UTC midnight even on weekends, regardless of the file's age.
    if today not in rows:
        try:
            fresh = _download(today)
            if fresh and max(fresh) >= max(rows, default=today - _MAX_LAG):
                # A partial response should never truncate a longer saved history.
                rows.update(fresh)
                cache.put_json("market", _CACHE_KEY, list(rows.values()))
        except (httpx.HTTPError, ValueError, OSError):
            pass
    if not rows or today - max(rows) > _MAX_LAG:
        return []
    return [
        Observation(date=day, value=row["value"], rating=row["value_classification"])
        for day, row in sorted(rows.items())
    ]


def crypto_sentiment(cache: DiskCache, *, now: datetime | None = None) -> MarketIndicator:
    today = (now or datetime.now(UTC)).astimezone(UTC).date()
    with _lock:
        history = _history(cache, today)
    latest = history[-1] if history else None
    change = None
    if len(history) >= 2 and history[-1].date - history[-2].date == timedelta(days=1):
        change = history[-1].value - history[-2].value
    return MarketIndicator(
        id="crypto_fear_greed",
        label="Crypto Fear & Greed",
        unit="index",
        value=latest.value if latest else None,
        as_of=latest.date if latest else None,
        rating=latest.rating if latest else None,
        change=change,
        change_pct=None,
        history=history,
        source="Alternative.me",
        source_url="https://alternative.me/crypto/fear-and-greed-index/",
        note=None,
    )
