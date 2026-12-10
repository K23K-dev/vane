"""Delayed QQQ puts from the Options Profit Calculator single-expiry API."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import Counter, deque
from datetime import UTC, date, datetime, timedelta

import httpx

from quantdesk.cache import DiskCache
from quantdesk.put_monitor import EASTERN, MAX_ROWS, PutRow, PutSnapshot, _count, _number, _regular_close


SOURCE = "Options Profit Calculator"
BASE = "https://www.optionsprofitcalculator.com/api/v1/data"
NAMESPACE = "qqq-opcalc-v1"
CHAIN_TTL = 30 * 60
_lock = threading.Lock()
_recent_requests: deque[float] = deque(maxlen=10)


class OpCalcError(RuntimeError):
    pass


def _request(cache: DiskCache, token: str, key: str, endpoint: str, params: dict) -> dict:
    # Free keys allow 1/second, 10/minute, 33/day and 1,000/month (New York).
    local = datetime.now(EASTERN)
    budget_key = f"{key}:usage:{local:%Y-%m}"
    usage = cache.get_json(NAMESPACE, budget_key, max_age_seconds=32 * 86400) or {}
    day = local.date().isoformat()
    daily = usage.get("daily", 0) if usage.get("date") == day else 0
    monthly = usage.get("monthly", 0)
    if daily >= 33 or monthly >= 1000:
        raise OpCalcError("The local Options Profit Calculator free request allowance is used up.")
    current = time.monotonic()
    if len(_recent_requests) == 10 and current - _recent_requests[0] < 60:
        raise OpCalcError("Options Profit Calculator reached its per-minute request limit. Try again in a minute.")
    if _recent_requests:
        time.sleep(max(0, 1.05 - (current - _recent_requests[-1])))
    _recent_requests.append(time.monotonic())
    cache.put_json(NAMESPACE, budget_key, {"date": day, "daily": daily + 1, "monthly": monthly + 1})
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
               "User-Agent": "Disclosed/0.1 options monitor"}
    try:
        response = httpx.get(f"{BASE}/{endpoint}", params=params, headers=headers, timeout=3.5,
                             follow_redirects=False)
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise OpCalcError("The Options Profit Calculator service could not be reached.") from None
    if response.status_code in (401, 403):
        raise OpCalcError("Options Profit Calculator rejected this request. Check the key and its API restrictions.")
    if response.status_code == 429:
        raise OpCalcError("Options Profit Calculator reached its request limit. Try again after the quota resets.")
    if response.status_code != 200:
        raise OpCalcError("Options Profit Calculator could not return the requested QQQ data.")
    try:
        envelope = response.json()
    except ValueError:
        raise OpCalcError("Options Profit Calculator returned an unreadable response.") from None
    if (not isinstance(envelope, dict) or envelope.get("success") is not True
            or not isinstance(envelope.get("data"), dict) or envelope["data"].get("symbol") != "QQQ"):
        raise OpCalcError("Options Profit Calculator returned an invalid QQQ response.")
    return envelope["data"]


def _parse_dates(data: object, now: datetime) -> list[date]:
    if not isinstance(data, dict) or data.get("symbol") != "QQQ" or not isinstance(data.get("expirations"), list):
        return []
    dates = set()
    for item in data["expirations"]:
        if not isinstance(item, dict) or not isinstance(item.get("expiry"), str):
            continue
        try:
            expiry = date.fromisoformat(item["expiry"])
        except ValueError:
            continue
        if now < _regular_close(expiry) + timedelta(minutes=15):
            dates.add(expiry)
    return sorted(dates)


def _parse_chain(data: dict, expiry: date, now: datetime, dates: list[date]) -> PutSnapshot:
    if (data.get("symbol") != "QQQ" or data.get("expiry") != expiry.isoformat()
            or not isinstance(data.get("puts"), list)):
        raise OpCalcError("Options Profit Calculator returned a mismatched QQQ put chain.")
    spot = _number(data.get("underlyingPrice"), positive=True)
    puts = []
    strikes: Counter[float] = Counter()
    for raw in data["puts"]:
        if not isinstance(raw, dict):
            continue
        strike = _number(raw.get("strike"), positive=True)
        if strike is None or strike >= 100000 or (spot and not 0.8 * spot <= strike <= 1.05 * spot):
            continue
        scaled = strike * 1000
        if not math.isclose(scaled, round(scaled), abs_tol=0.000001, rel_tol=0):
            continue
        # This API identifies puts by (underlying, expiry, strike). Ignore ambiguous strikes.
        symbol = f"QQQ{expiry:%y%m%d}P{round(scaled):08d}"
        if (raw.get("contractSymbol", symbol) != symbol or raw.get("multiplier", 100) != 100
                or raw.get("currency", "USD") != "USD"):
            continue
        strikes[strike] += 1
        bid = _number(raw.get("bid"))
        ask = _number(raw.get("ask"), positive=True)
        if bid is not None and ask is not None and bid > ask:
            continue
        if bid is None and ask is None:
            continue
        iv_pct = _number(raw.get("iv"), positive=True)
        puts.append(PutRow(symbol=symbol, strike=strike, bid=bid, ask=ask,
                           iv=iv_pct / 100 if iv_pct is not None else None,
                           last_price=_number(raw.get("last"), positive=True),
                           volume=_count(raw.get("volume")), open_interest=_count(raw.get("openInterest"))))
    puts = sorted((row for row in puts if strikes[row.strike] == 1), key=lambda row: row.strike)
    if not any(row.bid and row.ask for row in puts):
        raise OpCalcError("Options Profit Calculator returned no two-sided QQQ quotes in the selected strike range.")
    if len(puts) > MAX_ROWS:
        puts = [puts[round(i * (len(puts) - 1) / (MAX_ROWS - 1))] for i in range(MAX_ROWS)]
    # The feed supplies a delayed same-chain spot and mid-derived IV, but no market timestamp.
    return PutSnapshot(source=SOURCE, fetched_at=now, quote_kind="delayed", spot=spot,
                       expirations=dates, expiry=expiry, dte=(expiry - now.astimezone(EASTERN).date()).days,
                       puts=puts)


def load_opcalc_puts(requested: date | None, now: datetime, token: str, cache: DiskCache) -> PutSnapshot:
    if not token.strip():
        raise OpCalcError("Options Profit Calculator requires a free API key.")
    key = hashlib.sha256(token.encode()).hexdigest()
    today = now.astimezone(EASTERN).date()
    if not _lock.acquire(timeout=5):
        raise OpCalcError("An Options Profit Calculator request is in progress. Try again shortly.")
    try:
        listing_key = f"{key}:expirations:{today}"
        listing = cache.get_json(NAMESPACE, listing_key, max_age_seconds=86400)
        dates = _parse_dates(listing, now)
        if not dates:
            listing = _request(cache, token, key, "expirations", {"symbol": "QQQ"})
            dates = _parse_dates(listing, now)
            if not dates:
                raise OpCalcError("Options Profit Calculator returned no upcoming QQQ expirations.")
            cache.put_json(NAMESPACE, listing_key, listing)
        if requested and requested not in dates:
            return PutSnapshot(source=SOURCE, fetched_at=now, expirations=dates,
                               warnings=["This expiration is unavailable. Select another listed expiration."])
        expiry = requested or min(dates, key=lambda day: abs((day - today).days - 30))
        chain_key = f"{key}:chain:{expiry}"
        cached = cache.get_json(NAMESPACE, chain_key, max_age_seconds=CHAIN_TTL)
        if isinstance(cached, dict) and isinstance(cached.get("data"), dict):
            try:
                fetched = datetime.fromisoformat(cached["fetched_at"])
                if fetched.tzinfo and 0 <= (now - fetched).total_seconds() <= CHAIN_TTL:
                    result = _parse_chain(cached["data"], expiry, fetched, dates)
                    result.dte = (expiry - today).days
                    return result
            except (TypeError, ValueError, KeyError, OpCalcError):
                pass
        data = _request(cache, token, key, "chain", {"symbol": "QQQ", "expiry": expiry.isoformat()})
        result = _parse_chain(data, expiry, now, dates)
        cache.put_json(NAMESPACE, chain_key, {"data": data, "fetched_at": now.astimezone(UTC).isoformat()})
        return result
    finally:
        _lock.release()
