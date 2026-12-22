"""Inspect published data without starting a refresh or drawing on a quote allowance."""

from datetime import UTC, date, datetime, timedelta
from time import monotonic
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel

from backend.calendars.earnings import EarningsCalendar
from backend.calendars.economic import CALENDAR_GROUPS, EconomicCalendar
from backend.feed_http import market_client
from backend.health import market_dates, market_feeds, reading, report
from backend.hosted import crypto, snapshots
from backend.market.indicators import MarketSnapshot
from backend.market.sessions import DAY, latest_close_check
from backend.settings import PAGES_URL

_PAGES = ("bls", "claims", "macro", "vxo", "fred_daily", "tsp", "treasury")


class _Reading(BaseModel):
    status: Literal["ok", "fixed", "fallback", "missing", "stale"]
    as_of: date | AwareDatetime | None
    expected: date | None = None
    observations: dict[str, date] | None = None
    lagging: list[str] | None = None


def _pages(now: datetime) -> dict:
    try:
        response = market_client.get().get(f"{PAGES_URL}/freshness.json", timeout=3)
        data = response.raise_for_status().json()
        stamp = datetime.fromisoformat(data["checked_at"])
        if not stamp.tzinfo or stamp > now + timedelta(minutes=5):
            raise ValueError("Invalid Pages timestamp")
        # The longest scheduled gap is Saturday morning to Monday afternoon.
        max_age = timedelta(hours=56 if now.weekday() in (6, 0) else 24)
        feeds = {"pages": {"as_of": stamp, "status": "stale" if now - stamp > max_age else "ok"}}
        for name in _PAGES:
            item = _Reading.model_validate(data["feeds"][name])
            feeds["pages." + name] = item.model_dump(exclude_unset=True) if item.as_of else reading(None)
        return feeds
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return {"pages": reading(None)}


def _publication(now: datetime) -> dict:
    day = latest_close_check(now).date()
    # Allow the scheduled hour to complete before declaring a publication missing.
    due = snapshots._slot(now - timedelta(hours=1))
    latest = snapshots._slot(now)
    feeds = {}
    for section in ("summary", *snapshots.CHARTS):
        try:
            stamp = next((slot for slot in dict.fromkeys((latest, due))
                          if snapshots._blobs.exists(snapshots._key(section, slot))), None)
        except Exception:
            stamp = None
        feeds["file." + section] = reading(stamp, due)

    market = snapshots.read_snapshot("summary") or snapshots.read_snapshot("market")
    if isinstance(market, MarketSnapshot) and snapshots._pending(market, day):
        try:
            settled = snapshots._read_valid("settlement", snapshots._key("settlement", day))
            if isinstance(settled, MarketSnapshot) and snapshots._market_usable(settled, market):
                market = settled
        except Exception:
            feeds["settlement"] = reading(None, day)
    feeds.update(market_feeds(market_dates(market) if isinstance(market, MarketSnapshot) else {}, now))

    earnings = snapshots.read_snapshot("earnings")
    feeds["earnings"] = reading(earnings.fetched_at if isinstance(earnings, EarningsCalendar) else None, due)
    calendar = snapshots.read_snapshot("calendar")
    if isinstance(calendar, EconomicCalendar):
        feeds["calendar"] = reading(calendar.fetched_at, fallback=bool(calendar.unavailable_sources))
        for name in CALENDAR_GROUPS:
            stamp = calendar.source_fetched_at.get(name)
            # BLS and claims can legitimately come from a weekly schedule.
            cutoff = now.date() - 8 * DAY if name in {"BLS", "FRED"} else due
            feeds["calendar." + name] = reading(stamp, cutoff, fallback=name in calendar.unavailable_sources)
    else:
        feeds["calendar"] = reading(None)

    # Crypto snapshots contain yesterday's completed candles and today's sentiment.
    crypto_due = (now - timedelta(hours=5)).date()
    backup = crypto._recent(now.date(), int(monotonic() // 300))
    dates = {s.id: s.as_of for s in backup.indicators} if backup else {}
    feeds["btc"] = reading(dates.get("btc"), crypto_due - DAY)
    feeds["crypto_fear_greed"] = reading(dates.get("crypto_fear_greed"), crypto_due)
    return feeds


def data_health() -> dict:
    now = datetime.now(UTC)
    feeds = _publication(now) if snapshots._configured() else {"storage": reading(None)}
    feeds.update(_pages(now))
    return report(now, feeds)
