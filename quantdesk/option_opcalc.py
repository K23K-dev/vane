"""Delayed calls and puts from the Options Profit Calculator single-expiry API."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import Counter, deque
from datetime import UTC, date, datetime
from typing import TypeVar

import httpx

from quantdesk import USER_AGENT
from quantdesk.cache import DiskCache
from quantdesk.option_chain import (
    EASTERN,
    CallRow,
    CallSnapshot,
    PutRow,
    PutSnapshot,
    default_expiry,
    in_strike_range,
    occ_root,
    options_close,
    quote_count,
    quote_number,
    sorted_strikes,
)

SOURCE = "Options Profit Calculator"
BASE = "https://www.optionsprofitcalculator.com/api/v1/data"
NAMESPACE = "qqq-opcalc-v1"
CHAIN_TTL = 30 * 60
SnapshotT = TypeVar("SnapshotT", PutSnapshot, CallSnapshot)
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
               "User-Agent": f"{USER_AGENT} options monitor"}
    try:
        response = httpx.get(f"{BASE}/{endpoint}", params=params, headers=headers, timeout=3.5,
                             follow_redirects=False)
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise OpCalcError("The Options Profit Calculator service could not be reached.") from None
    if response.status_code in (401, 403):
        raise OpCalcError("Options Profit Calculator rejected this request. Check the key and its API restrictions.")
    if response.status_code == 429:
        raise OpCalcError("Options Profit Calculator reached its request limit. Try again after the quota resets.")
    ticker = params["symbol"]
    if response.status_code != 200:
        raise OpCalcError(f"Options Profit Calculator could not return the requested {ticker} data.")
    try:
        envelope = response.json()
    except ValueError:
        raise OpCalcError("Options Profit Calculator returned an unreadable response.") from None
    if (not isinstance(envelope, dict) or envelope.get("success") is not True
            or not isinstance(envelope.get("data"), dict) or envelope["data"].get("symbol") != ticker):
        raise OpCalcError(f"Options Profit Calculator returned an invalid {ticker} response.")
    return envelope["data"]


def _parse_dates(data: object, now: datetime, ticker: str = "QQQ") -> list[date]:
    if not isinstance(data, dict) or data.get("symbol") != ticker or not isinstance(data.get("expirations"), list):
        return []
    dates = set()
    for item in data["expirations"]:
        if not isinstance(item, dict) or not isinstance(item.get("expiry"), str):
            continue
        try:
            expiry = date.fromisoformat(item["expiry"])
        except ValueError:
            continue
        if now < options_close(expiry, ticker):
            dates.add(expiry)
    return sorted(dates)


def _matches_chain(data: object, ticker: str, expiry: date) -> bool:
    return (isinstance(data, dict) and data.get("symbol") == ticker and data.get("expiry") == expiry.isoformat()
            and any(isinstance(data.get(key), list) for key in ("puts", "calls")))


def _parse_chain(
    data: dict, expiry: date, now: datetime, dates: list[date], ticker: str = "QQQ",
    snapshot_type: type[SnapshotT] = PutSnapshot,
) -> SnapshotT:
    side = snapshot_type.side
    field = side + "s"
    if not _matches_chain(data, ticker, expiry) or not isinstance(data.get(field), list):
        raise OpCalcError(f"Options Profit Calculator returned a mismatched {ticker} {side} chain.")
    spot = quote_number(data.get("underlyingPrice"), positive=True)
    prefix = f"{occ_root(ticker)}{expiry:%y%m%d}{side[0].upper()}"
    row_type = CallRow if side == "call" else PutRow
    rows = []
    strikes: Counter[float] = Counter()
    for raw in data[field]:
        if not isinstance(raw, dict):
            continue
        strike = quote_number(raw.get("strike"), positive=True)
        if strike is None or strike >= 100000 or not in_strike_range(strike, spot, side):
            continue
        scaled = strike * 1000
        if not math.isclose(scaled, round(scaled), abs_tol=0.000001, rel_tol=0):
            continue
        # The API identifies the side by array and generally omits contract metadata.
        symbol = f"{prefix}{round(scaled):08d}"
        if (raw.get("contractSymbol", symbol) != symbol or raw.get("multiplier", 100) != 100
                or raw.get("currency", "USD") != "USD" or raw.get("contractSize", "REGULAR") != "REGULAR"
                or any(str(raw[k]).lower() not in (side, side[0]) for k in ("type", "optionType") if k in raw)):
            continue
        strikes[strike] += 1
        bid = quote_number(raw.get("bid"))
        ask = quote_number(raw.get("ask"), positive=True)
        if bid is not None and ask is not None and bid > ask:
            continue
        if bid is None and ask is None:
            continue
        iv_pct = quote_number(raw.get("iv"), positive=True)
        rows.append(row_type(
            symbol=symbol, strike=strike, bid=bid, ask=ask, iv=iv_pct / 100 if iv_pct is not None else None,
            last_price=quote_number(raw.get("last"), positive=True),
            volume=quote_count(raw.get("volume")), open_interest=quote_count(raw.get("openInterest")),
        ))
    unique = [row for row in rows if strikes[row.strike] == 1]
    if not any(row.bid and row.ask for row in unique):
        raise OpCalcError(
            f"Options Profit Calculator returned no two-sided {ticker} {side} quotes in the selected strike range."
        )
    # The feed supplies a delayed same-chain spot and mid-derived IV, but no market timestamp.
    return snapshot_type(
        ticker=ticker, source=SOURCE, fetched_at=now, quote_kind="delayed", spot=spot,
        expirations=dates, expiry=expiry, dte=(expiry - now.astimezone(EASTERN).date()).days,
        **{field: sorted_strikes(unique)},
    )


def load_opcalc_puts(
    requested: date | None, now: datetime, token: str, cache: DiskCache, ticker: str = "QQQ",
) -> PutSnapshot:
    return _load_chain(requested, now, token, cache, ticker, PutSnapshot)


def load_opcalc_calls(
    requested: date | None, now: datetime, token: str, cache: DiskCache, ticker: str = "QQQ",
) -> CallSnapshot:
    return _load_chain(requested, now, token, cache, ticker, CallSnapshot)


def _load_chain(
    requested: date | None, now: datetime, token: str, cache: DiskCache, ticker: str,
    snapshot_type: type[SnapshotT],
) -> SnapshotT:
    if not token.strip():
        raise OpCalcError("Options Profit Calculator requires a free API key.")
    key = hashlib.sha256(token.encode()).hexdigest()
    # Retain existing QQQ entries. All tickers share the original per-key budget.
    quote_key = key if ticker == "QQQ" else f"{key}:{ticker}"
    today = now.astimezone(EASTERN).date()
    if not _lock.acquire(timeout=5):
        raise OpCalcError("An Options Profit Calculator request is in progress. Try again shortly.")
    try:
        listing_key = f"{quote_key}:expirations:{today}"
        listing = cache.get_json(NAMESPACE, listing_key, max_age_seconds=86400)
        dates = _parse_dates(listing, now, ticker)
        if not dates:
            listing = _request(cache, token, key, "expirations", {"symbol": ticker})
            dates = _parse_dates(listing, now, ticker)
            if not dates:
                raise OpCalcError(f"Options Profit Calculator returned no upcoming {ticker} expirations.")
            cache.put_json(NAMESPACE, listing_key, listing)
        if requested and requested not in dates:
            return snapshot_type(
                ticker=ticker, source=SOURCE, fetched_at=now, expirations=dates,
                warnings=[f"This expiration is unavailable for {ticker}. Select another listed expiration."],
            )
        expiry = requested or default_expiry(dates, today)
        # OPC returns both sides together. Reuse that one request even when one side lacks quotes.
        chain_key = f"{quote_key}:chain:{expiry}"
        cached = cache.get_json(NAMESPACE, chain_key, max_age_seconds=CHAIN_TTL)
        if isinstance(cached, dict) and _matches_chain(cached.get("data"), ticker, expiry):
            try:
                fetched = datetime.fromisoformat(cached["fetched_at"])
            except (TypeError, ValueError, KeyError):
                pass
            else:
                if fetched.tzinfo and 0 <= (now - fetched).total_seconds() <= CHAIN_TTL:
                    result = _parse_chain(cached["data"], expiry, fetched, dates, ticker, snapshot_type)
                    result.dte = (expiry - today).days
                    return result
        data = _request(cache, token, key, "chain", {"symbol": ticker, "expiry": expiry.isoformat()})
        if _matches_chain(data, ticker, expiry):
            cache.put_json(NAMESPACE, chain_key, {"data": data, "fetched_at": now.astimezone(UTC).isoformat()})
        return _parse_chain(data, expiry, now, dates, ticker, snapshot_type)
    finally:
        _lock.release()
