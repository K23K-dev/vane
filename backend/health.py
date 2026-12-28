"""Date-only diagnostics. Never fetch a quote or retain a user's symbol to check health."""

from __future__ import annotations

from datetime import UTC, date, datetime
from threading import Lock

from backend.market.indicators import INDICATORS, MONTHLY_INDICATORS, SECTORS, MarketSnapshot
from backend.market.sessions import DAY, EASTERN, federal_session_on_or_before, latest_close_check, previous_trading_day


def expected_day(name: str, session: date) -> date:
    if name == "effr":
        return federal_session_on_or_before(session - DAY)
    if name in {"yield_curve", "treasury10y"}:
        return federal_session_on_or_before(session)
    return session


def pending_closes(market: MarketSnapshot, day: date, *, settle: bool = False) -> set[str]:
    """Visitors repair late closes. Only overnight settlement retries gaps behind current quotes."""
    pending = {
        s.id for s in market.indicators if s.id not in MONTHLY_INDICATORS
        and (s.value is None or not s.as_of or s.as_of < expected_day(s.id, day)
             or (settle and s.as_of == day and s.has_prior_gap))
    }
    if any(not s.as_of or s.as_of < day or (settle and s.as_of == day and s.day_pct is None)
           for s in market.sectors):
        pending.add("sector_breadth")
    return pending


def reading(stamp: date | None, expected: date | None = None, *, fallback: bool = False,
            observations: dict[str, date] | None = None) -> dict:
    if stamp is None:
        status = "missing"
    elif expected and (stamp.date() if isinstance(stamp, datetime) else stamp) < expected:
        status = "stale"
    else:
        status = "fallback" if fallback else "ok"
    item = {"status": status, "as_of": stamp}
    if expected:
        item["expected"] = expected
    if observations:
        item["observations"] = observations
    return item


def market_dates(snapshot: MarketSnapshot) -> dict[str, date | None]:
    dates = {s.id: s.as_of for s in snapshot.indicators if s.value is not None}
    for series in snapshot.indicators:
        if series.has_prior_gap:
            prior = series.previous_observation
            dates[series.id + ".previous"] = prior.date if prior else None
    dates.update({s.ticker: s.as_of for s in snapshot.sectors if s.day_pct is not None})
    return dates


def market_feeds(dates: dict[str, date | None], now: datetime) -> dict[str, dict]:
    session = latest_close_check(now).date()
    today = now.astimezone(EASTERN).date()
    feeds = {}
    for info in INDICATORS:
        due = info.expected_month(today) if info.monthly else expected_day(info.id, session)
        stamp = dates.get(info.id)
        feeds[info.id] = reading(stamp, due)
        prior = info.id + ".previous"
        if stamp and prior in dates:
            feeds[prior] = reading(dates[prior], previous_trading_day(stamp))
    for ticker in SECTORS:
        feeds[ticker] = reading(dates.get(ticker), session)
    return feeds


# On-demand feeds have no global publication. Describe only the last response
# in this process, separately from scheduled data and without triggering requests.
_lock = Lock()
_observed: dict[str, dict] = {}
_local_market: dict[str, date | None] = {}


def observe(name: str, stamp: date | None, *, fallback: bool = False) -> None:
    with _lock:
        _observed[name] = {**reading(stamp, fallback=fallback), "seen_at": datetime.now(UTC)}


def observe_market(snapshot: MarketSnapshot) -> None:
    global _local_market
    with _lock:
        _local_market = market_dates(snapshot)


def report(now: datetime, feeds: dict[str, dict] | None = None) -> dict:
    with _lock:
        observed = _observed.copy()
        if feeds is None:
            feeds = market_feeds(_local_market, now) if _local_market else {}
    degraded = [key for key, feed in feeds.items() if feed["status"] not in {"ok", "fixed"}]
    status = "degraded" if degraded else "ok" if feeds else "idle"
    return {"status": status, "checked_at": now, "issues": degraded, "feeds": feeds, "observed": observed}
