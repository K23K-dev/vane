"""Delayed calls and puts from the Options Profit Calculator single-expiry API."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from collections import deque
from datetime import UTC, date, datetime, timedelta

import httpx

from backend import USER_AGENT
from backend.cache import DiskCache
from backend.hosted.quotes import QuoteCache
from backend.market.sessions import EASTERN, next_open, session
from backend.options.chain import (
    CallRow,
    CallSnapshot,
    ChainAnalytics,
    OptionRow,
    PutRow,
    PutSnapshot,
    Side,
    SnapshotT,
    StraddleMove,
    StrikeMetrics,
    default_expiry,
    in_strike_range,
    occ_prefix,
    occ_symbol,
    options_close,
    quote_count,
    quote_number,
    sorted_strikes,
    two_sided,
)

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
    if len(_recent_requests) == _recent_requests.maxlen and current - _recent_requests[0] < 60:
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
    except (httpx.HTTPError, ValueError):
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


def _contracts(
    records: object, expiry: date, ticker: str, side: Side, spot: float | None,
) -> dict[float, OptionRow | None]:
    if not isinstance(records, list):
        return {}
    prefix = occ_prefix(ticker, expiry, side)
    expiry_date = expiry.isoformat()
    row_type = CallRow if side == "call" else PutRow
    rows: dict[float, OptionRow | None] = {}
    for raw in records:
        if not isinstance(raw, dict):
            continue
        strike = quote_number(raw.get("strike"), positive=True)
        if strike is None:
            continue
        symbol = occ_symbol(prefix, strike)
        if symbol is None:
            continue
        strike = round(strike, 3)
        # Keep the union of both table ranges before any table downsampling.
        if not (in_strike_range(strike, spot, "put") or in_strike_range(strike, spot, "call")):
            continue
        # The API identifies the side by array and generally omits contract metadata.
        if (raw.get("contractSymbol", symbol) != symbol or raw.get("multiplier", 100) != 100
                or raw.get("expiry", expiry_date) != expiry_date
                or raw.get("underlyingSymbol", ticker) != ticker
                or raw.get("currency", "USD") != "USD" or raw.get("contractSize", "REGULAR") != "REGULAR"
                or any(str(raw[k]).lower() not in (side, side[0]) for k in ("type", "optionType") if k in raw)):
            continue
        bid = quote_number(raw.get("bid"))
        ask = quote_number(raw.get("ask"), positive=True)
        if strike in rows or (bid is not None and ask is not None and bid > ask):
            # Preserve the listed strike so a bad ATM market cannot shift the straddle.
            rows[strike] = None
            continue
        iv_pct = quote_number(raw.get("iv"), positive=True) if bid and ask else None
        rows[strike] = row_type(
            symbol=symbol, strike=strike, bid=bid, ask=ask, iv=iv_pct / 100 if iv_pct is not None else None,
            last_price=quote_number(raw.get("last"), positive=True),
            volume=quote_count(raw.get("volume")), open_interest=quote_count(raw.get("openInterest")),
        )
    return rows


def _analytics(
    spot: float, calls: dict[float, OptionRow | None], puts: dict[float, OptionRow | None],
) -> ChainAnalytics:
    strikes = sorted(calls.keys() | puts.keys())
    nearest = min(abs(strike - spot) for strike in strikes)
    move = None
    metrics = []
    for strike in strikes:
        call, put = calls.get(strike), puts.get(strike)
        if not call and not put:
            continue
        metrics.append(StrikeMetrics(
            strike=strike, call_iv=call.iv if call else None, put_iv=put.iv if put else None,
            call_volume=call.volume if call else None, put_volume=put.volume if put else None,
            call_oi=call.open_interest if call else None, put_oi=put.open_interest if put else None,
        ))
        # Only the nearest listed strike (including ties) can stand in for ATM.
        if (move is None and nearest <= 0.05 * spot and math.isclose(abs(strike - spot), nearest)
                and call and put and two_sided(call) and two_sided(put)):
            premium = round((call.bid + call.ask + put.bid + put.ask) / 2, 6)
            if 0 < premium < strike:
                move = StraddleMove(strike=strike, premium=premium,
                                    lower=round(strike - premium, 6), upper=round(strike + premium, 6))
    return ChainAnalytics(move=move, strikes=metrics)


def _refresh_after(fetched: datetime, expiry: date, ticker: str) -> datetime:
    # Wait for a final delayed quote after the close, then sleep until the next session.
    interval = timedelta(seconds=CHAIN_TTL)
    opening, _ = session(fetched)
    if fetched >= options_close(opening.date(), ticker) + interval:
        return next_open(fetched)
    return min(fetched + interval, options_close(expiry, ticker))


def _parse_chain(
    data: dict, expiry: date, now: datetime, dates: list[date], ticker: str = "QQQ",
    snapshot_type: type[SnapshotT] = PutSnapshot,
) -> SnapshotT:
    side = snapshot_type.side
    field = side + "s"
    if not _matches_chain(data, ticker, expiry) or not isinstance(data.get(field), list):
        raise OpCalcError(f"Options Profit Calculator returned a mismatched {ticker} {side} chain.")
    spot = quote_number(data.get("underlyingPrice"), positive=True)
    calls = _contracts(data.get("calls"), expiry, ticker, "call", spot)
    puts = _contracts(data.get("puts"), expiry, ticker, "put", spot)
    contracts = calls if side == "call" else puts
    rows = [row for row in contracts.values() if row and in_strike_range(row.strike, spot, side)
            and (row.bid is not None or row.ask is not None)]
    if not any(map(two_sided, rows)):
        raise OpCalcError(
            f"Options Profit Calculator returned no two-sided {ticker} {side} quotes in the selected strike range."
        )
    # The feed supplies a delayed same-chain spot and mid-derived IV, but no market timestamp.
    return snapshot_type(
        ticker=ticker, source=SOURCE, fetched_at=now, quote_kind="delayed", spot=spot,
        refresh_after=_refresh_after(now, expiry, ticker),
        expirations=dates, expiry=expiry, dte=(expiry - now.astimezone(EASTERN).date()).days,
        analytics=_analytics(spot, calls, puts) if spot else None,
        **{field: sorted_strikes(rows)},
    )


def load_opcalc_puts(
    requested: date | None, now: datetime, token: str, cache: DiskCache, ticker: str = "QQQ",
) -> PutSnapshot:
    return _load_chain(requested, now, token, cache, ticker, PutSnapshot)


def load_opcalc_calls(
    requested: date | None, now: datetime, token: str, cache: DiskCache, ticker: str = "QQQ",
) -> CallSnapshot:
    return _load_chain(requested, now, token, cache, ticker, CallSnapshot)


def _share(shared: QuoteCache | None, key: str, value: dict, ttl: int) -> None:
    if shared is None:
        return
    # Vercel meters serialized JSON in 8 KiB units. Keep large chains local.
    try:
        size = len(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError):
        return
    if size <= 512 * 1024:
        shared.set(key, value, ttl=ttl)


def _cached_chain(
    cached: object, expiry: date, now: datetime, dates: list[date], ticker: str, snapshot_type: type[SnapshotT],
) -> SnapshotT | None:
    if not isinstance(cached, dict) or not _matches_chain(cached.get("data"), ticker, expiry):
        return None
    try:
        fetched = datetime.fromisoformat(cached["fetched_at"])
    except (TypeError, ValueError, KeyError):
        return None
    # Copying a shared quote to disk must never restart the 30-minute clock.
    if not fetched.tzinfo or not 0 <= (now - fetched).total_seconds() < CHAIN_TTL:
        return None
    if now >= _refresh_after(fetched, expiry, ticker):
        return None
    result = _parse_chain(cached["data"], expiry, fetched, dates, ticker, snapshot_type)
    result.dte = (expiry - now.astimezone(EASTERN).date()).days
    return result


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
    shared = QuoteCache("opcalc") if os.getenv("VERCEL") == "1" else None
    if not _lock.acquire(timeout=5):
        raise OpCalcError("An Options Profit Calculator request is in progress. Try again shortly.")
    try:
        listing_key = f"{quote_key}:expirations:{today}"
        listing = cache.get_json(NAMESPACE, listing_key, max_age_seconds=86400)
        dates = _parse_dates(listing, now, ticker)
        if not dates:
            listing = shared.get(listing_key) if shared else None
            dates = _parse_dates(listing, now, ticker)
            if not dates:
                listing = _request(cache, token, key, "expirations", {"symbol": ticker})
                dates = _parse_dates(listing, now, ticker)
                if not dates:
                    raise OpCalcError(f"Options Profit Calculator returned no upcoming {ticker} expirations.")
                _share(shared, listing_key, listing, 86400)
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
        result = _cached_chain(cached, expiry, now, dates, ticker, snapshot_type)
        if result:
            return result
        if shared:
            cached = shared.get(chain_key)
            try:
                result = _cached_chain(cached, expiry, now, dates, ticker, snapshot_type)
            except (OpCalcError, ValueError, OverflowError):
                result = None
            if result:
                cache.put_json(NAMESPACE, chain_key, cached)
                return result
        data = _request(cache, token, key, "chain", {"symbol": ticker, "expiry": expiry.isoformat()})
        entry = {"data": data, "fetched_at": now.astimezone(UTC).isoformat()}
        if _matches_chain(data, ticker, expiry):
            cache.put_json(NAMESPACE, chain_key, entry)
        result = _parse_chain(data, expiry, now, dates, ticker, snapshot_type)
        _share(shared, chain_key, entry, CHAIN_TTL)
        return result
    finally:
        _lock.release()
