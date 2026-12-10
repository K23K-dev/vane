from __future__ import annotations

import logging
import math
import threading
from hashlib import sha256
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from pandas.tseries.holiday import (
    AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday, sunday_to_monday,
)
from pydantic import BaseModel, Field, ValidationError

from quantdesk.cache import DiskCache
from quantdesk.settings import is_hosted, option_quote_token


EASTERN = ZoneInfo("America/New_York")
SOURCE = "Yahoo Finance via yfinance"
MAX_ROWS = 120
RESPONSE_TIMEOUT = 15
log = logging.getLogger(__name__)


class PutRow(BaseModel):
    symbol: str
    strike: float
    bid: float | None = None
    ask: float | None = None
    iv: float | None = None
    delta: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    last_price: float | None = None
    last_trade_at: datetime | None = None
    trade_iv_estimate: float | None = None
    trade_spot: float | None = None
    trade_dte: float | None = None
    trade_rate: float | None = None
    trade_dividend: float | None = None


class PutSnapshot(BaseModel):
    ticker: str = "QQQ"
    source: str = SOURCE
    import_scope: Literal["browser", "desktop"] = "desktop"
    fetched_at: datetime
    spot: float | None = None
    spot_as_of: datetime | None = None
    quote_as_of: datetime | None = None
    quote_kind: Literal["end_of_day", "delayed"] | None = None
    quote_date: date | None = None
    quote_dte: float | None = None
    quote_issue: str | None = None
    quote_setup_required: bool = False
    quote_fallback: bool = False
    quote_cached: bool = False
    expirations: list[date] = Field(default_factory=list)
    expiry: date | None = None
    dte: int | None = None
    puts: list[PutRow] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _number(value: object, *, positive: bool = False) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, datetime) and not pd.isna(value) and value.tzinfo:
        return value.astimezone(UTC)
    epoch = _number(value, positive=True)
    if epoch is not None:
        try:
            return datetime.fromtimestamp(epoch, UTC)
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _count(value: object) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number.is_integer() else None


def _regular_close(day: date) -> datetime:
    # Listed U.S. expiries omit full holidays. These recurring short sessions
    # close at 1 p.m. ET (eligible ETF options can trade another 15 minutes).
    short = (day.month, day.day) in {(7, 3), (12, 24)} or (
        day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29
    )
    return datetime.combine(day, time(13 if short else 16), EASTERN)


@lru_cache(maxsize=8)
def _market_holidays(year: int) -> frozenset[date]:
    # The regular U.S. equity/ETF options calendar. A Saturday New Year's
    # Day does not close the exchange on the preceding year's final Friday.
    calendar = AbstractHolidayCalendar(rules=[
        Holiday("New Year", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, observance=nearest_workday),
        Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
        USLaborDay, USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ])
    return frozenset(calendar.holidays(f"{year}-01-01", f"{year}-12-31").date)


def _latest_open(now: datetime) -> datetime:
    local = now.astimezone(EASTERN)
    day = local.date()
    if local.time() < time(9, 30):
        day -= timedelta(days=1)
    while day.weekday() >= 5 or day in _market_holidays(day.year):
        day -= timedelta(days=1)
    return datetime.combine(day, time(9, 30), EASTERN)


def _newer_market(candidate: PutSnapshot, previous: PutSnapshot, now: datetime, *, allow_equal: bool = False) -> bool:
    before = previous.quote_as_of or previous.spot_as_of
    after = candidate.quote_as_of or candidate.spot_as_of
    if not before or not after or not before <= after <= now:
        return False
    if candidate.quote_as_of and previous.quote_as_of:
        return allow_equal or after > before
    if not candidate.quote_as_of and not previous.quote_as_of and candidate.source == previous.source:
        # A fresh read of the same untimestamped chain can update its prices
        # within one session, provided the underlying has not gone backwards.
        return candidate.fetched_at > previous.fetched_at or (allow_equal and candidate.fetched_at == previous.fetched_at)
    # Yahoo does not timestamp individual bids and asks. A later underlying
    # session identifies a later chain observation, not an option quote time.
    return after.astimezone(EASTERN).date() > before.astimezone(EASTERN).date()


def _rows(records: list[dict], spot: float | None, expiry: date, now: datetime) -> list[PutRow]:
    result = []
    for raw in records:
        strike = _number(raw.get("strike"), positive=True)
        if strike is None or (spot is not None and not 0.8 * spot <= strike <= 1.05 * spot):
            continue
        symbol = str(raw.get("contractSymbol"))
        # Adjusted OCC roots carry a numeric suffix (e.g. QQQ1). Require the
        # exact unadjusted root, expiry, put side, strike, regular size and USD.
        expected_symbol = f"QQQ{expiry:%y%m%d}P{round(1000 * strike):08d}"
        if symbol != expected_symbol or raw.get("contractSize") != "REGULAR" or raw.get("currency") != "USD":
            continue
        bid = _number(raw.get("bid"), positive=True)
        ask = _number(raw.get("ask"), positive=True)
        if bid is not None and ask is not None and bid > ask:
            bid = ask = None
        iv = _number(raw.get("impliedVolatility"), positive=True)
        # Unquoted Yahoo rows can contain placeholder IVs, including powers of two.
        if not bid or not ask or iv is None or iv <= 0.0001:
            iv = None
        last_trade = _timestamp(raw.get("lastTradeDate"))
        if last_trade is not None and last_trade > now:
            last_trade = None
        result.append(PutRow(
            symbol=symbol, strike=strike, bid=bid, ask=ask, iv=iv,
            volume=_count(raw.get("volume")), open_interest=_count(raw.get("openInterest")),
            last_price=_number(raw.get("lastPrice"), positive=True) if last_trade else None,
            last_trade_at=last_trade,
        ))
    result.sort(key=lambda item: item.strike)
    if len(result) > MAX_ROWS:
        return [result[round(i * (len(result) - 1) / (MAX_ROWS - 1))] for i in range(MAX_ROWS)]
    return result


def _american_put(spot: float, strike: float, years: float, vol: float, rate: float, dividend: float) -> float:
    # A recombining Jarrow-Rudd tree has valid probabilities even for very low IV.
    steps = 64
    dt = years / steps
    drift = (rate - dividend - vol * vol / 2) * dt
    jump = vol * math.sqrt(dt)
    down = math.exp(drift - jump)
    ratio = math.exp(2 * jump)
    discount_half = math.exp(-rate * dt) / 2
    prices = [spot * down ** steps * ratio ** i for i in range(steps + 1)]
    values = [max(0, strike - price) for price in prices]
    for level in range(steps, 0, -1):
        for i in range(level):
            prices[i] /= down
            values[i] = max(strike - prices[i], discount_half * (values[i] + values[i + 1]))
    return values[0]


def _implied_vol(spot: float, strike: float, days: float, premium: float, rate: float, dividend: float) -> float | None:
    if premium <= max(strike - spot, 0) or premium >= strike:
        return None
    low, high = 0.01, 3.0
    years = days / 365
    def price(vol: float) -> float:
        return _american_put(spot, strike, years, vol, rate, dividend)
    if not price(low) < premium < price(high):
        return None
    for _ in range(16):
        mid = (low + high) / 2
        if price(mid) < premium:
            low = mid
        else:
            high = mid
    return round((low + high) / 2, 5)


def _estimate_trade_ivs(snapshot: PutSnapshot, instrument: yf.Ticker) -> None:
    if not snapshot.expiry or snapshot.dte is None or snapshot.dte > 90:
        return
    settle = _regular_close(snapshot.expiry)
    earliest = snapshot.fetched_at - timedelta(days=8)
    candidates = [row for row in snapshot.puts if row.last_price and row.last_trade_at
                  and earliest < row.last_trade_at < min(settle, snapshot.fetched_at)]
    if not candidates:
        return
    # Fetch only while a fresh option chain is being assembled. Exact minutes only.
    minutes = instrument.history(period="5d", interval="1m", prepost=True, actions=False,
                                 auto_adjust=False, timeout=8, raise_errors=True)
    distributions = instrument.history(period="2y", interval="1d", actions=True,
                                       auto_adjust=False, timeout=8, raise_errors=True)
    bills = yf.Ticker("^IRX").history(period="1mo", interval="1d", auto_adjust=False,
                                     actions=False, timeout=8, raise_errors=True)
    if distributions.empty:
        return
    closes = {stamp.to_pydatetime().astimezone(UTC): value for stamp, value in minutes["Close"].items()}
    history_start = distributions.index.min().date()
    payments = [(stamp.date(), value) for stamp, value in distributions["Dividends"].items() if value > 0]
    rates = sorted((stamp.date(), value) for stamp, value in bills["Close"].items() if _number(value) is not None)
    for row in candidates:
        trade = row.last_trade_at
        trade_minute = trade.replace(second=0, microsecond=0)
        if trade_minute not in closes:
            continue
        # The current bar can contain QQQ trades later than the option execution.
        # Require consecutive exact minutes and take only the completed bar.
        minute_spot = _number(closes.get(trade_minute - timedelta(minutes=1)), positive=True)
        trade_day = trade.astimezone(EASTERN).date()
        year_ago = trade_day - timedelta(days=365)
        rate = next((value / 100 for day, value in reversed(rates)
                     if trade_day - timedelta(days=7) <= day < trade_day), None)
        if minute_spot is None or rate is None or history_start > year_ago:
            continue
        # Ex-dividend dates and payments through the trade day only.
        dividend = sum(value for day, value in payments if year_ago < day <= trade_day) / minute_spot
        days = (settle.astimezone(UTC) - trade).total_seconds() / 86400
        estimate = _implied_vol(minute_spot, row.strike, days, row.last_price, rate, dividend)
        if estimate is not None:
            row.trade_iv_estimate = estimate
            row.trade_spot = minute_spot
            row.trade_dte = round(days, 6)
            row.trade_rate = rate
            row.trade_dividend = dividend
    if any(row.trade_iv_estimate is not None for row in candidates):
        snapshot.warnings.append("Last-trade IV estimates use the preceding QQQ minute close, a 64-step American "
                                 "put model, the prior 13-week Treasury bill close as a rate proxy, and trailing "
                                 "cash dividends through the trade date.")


def load_yahoo_puts(requested: date | None, now: datetime) -> PutSnapshot:
    local_time = now.astimezone(EASTERN)
    today = local_time.date()
    instrument = yf.Ticker("QQQ")
    dates = sorted({date.fromisoformat(value) for value in instrument.options})
    dates = [day for day in dates if day > today or (day == today and local_time < _regular_close(day) + timedelta(minutes=15))]
    if not dates:
        raise RuntimeError("No upcoming QQQ expirations returned")
    snapshot = PutSnapshot(fetched_at=now, expirations=dates)
    if requested is not None and requested not in dates:
        snapshot.warnings.append("This expiration is unavailable. Select another listed expiration.")
        return snapshot
    selected = requested or min(dates, key=lambda day: abs((day - today).days - 30))
    snapshot.expiry = selected
    snapshot.dte = (selected - today).days
    try:
        chain = instrument.option_chain(selected.isoformat())
    except Exception:
        log.warning("QQQ expiration %s unavailable", selected, exc_info=True)
        snapshot.warnings.append("The selected QQQ chain is temporarily unavailable. Other expirations may have data.")
        return snapshot
    if chain.puts is None or chain.puts.empty:
        snapshot.warnings.append("Yahoo returned no puts for this expiration. Other expirations may have data.")
        return snapshot
    quote = chain.underlying or {}
    if quote.get("symbol") != "QQQ" or quote.get("currency") != "USD":
        quote = {}
    snapshot.spot = _number(quote.get("regularMarketPrice"), positive=True)
    snapshot.spot_as_of = _timestamp(quote.get("regularMarketTime"))
    snapshot.puts = _rows(chain.puts.to_dict("records"), snapshot.spot, selected, now)
    if not snapshot.spot or not snapshot.spot_as_of:
        snapshot.warnings.append("The QQQ regular-session price or its timestamp is missing.")
    if not snapshot.puts:
        snapshot.warnings.append("No standard QQQ puts were returned in the selected strike range.")
    elif not any(row.bid and row.ask for row in snapshot.puts):
        snapshot.warnings.append("Yahoo returned no two-sided quotes in this strike range. Last trades are historical.")
    else:
        snapshot.warnings.append("Yahoo does not timestamp the bid and ask. Check a current broker quote before trading.")
    try:
        _estimate_trade_ivs(snapshot, instrument)
    except Exception:
        log.warning("QQQ historical volatility inputs unavailable", exc_info=True)
        snapshot.warnings.append("The minute price or Treasury input for historical IV estimates is unavailable.")
    return snapshot


class PutMonitor:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self.hosted = is_hosted()
        self.quote_namespace = "qqq-puts-hosted" if self.hosted else "qqq-puts"
        self.csv_path = cache.root.parent / "qqq-quotes.csv"
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qqq-puts")
        self._pending: dict[str, Future[PutSnapshot]] = {}

    def _cached(self, key: str, age_seconds: int) -> PutSnapshot | None:
        raw = self.cache.get_json(self.quote_namespace, key, max_age_seconds=age_seconds)
        if raw is None:
            return None
        try:
            return PutSnapshot.model_validate(raw)
        except ValidationError:
            return None

    def _previous_quote(self, feed: str, expiry: date | None, now: datetime) -> PutSnapshot | None:
        cached = self._cached(f"quoted:{feed}:{expiry or 'default'}", 7 * 86400)
        if not cached or not cached.expiry:
            return None
        observed = cached.quote_as_of or cached.fetched_at
        if (observed > now or now - observed > timedelta(days=7)
                or now >= _regular_close(cached.expiry) + timedelta(minutes=15)
                or (expiry is not None and cached.expiry != expiry)):
            return None
        cached.dte = (cached.expiry - now.astimezone(EASTERN).date()).days
        cached.expirations = [day for day in cached.expirations if now < _regular_close(day) + timedelta(minutes=15)]
        return cached

    def _fallback(self, key: str, result: PutSnapshot, feed: str, expiry: date | None) -> PutSnapshot:
        cached = self._previous_quote(feed, expiry, result.fetched_at) or self._cached(key, 12 * 3600)
        if cached is not None and (result.expiry is None or cached.expiry == result.expiry):
            cached.quote_fallback = True
            cached.quote_cached = True
            cached.quote_issue = "Showing a cached snapshot. " + result.warnings[0]
            cached.warnings.insert(0, cached.quote_issue)
            return cached
        return result

    def _save(self, key: str, feed: str, expiry: date | None, result: PutSnapshot) -> PutSnapshot:
        if result.quote_as_of and result.expiry:
            settle = _regular_close(result.expiry).astimezone(UTC)
            result.quote_dte = max(0, (settle - result.quote_as_of).total_seconds() / 86400)
        encoded = result.model_dump(mode="json")
        self.cache.put_json(self.quote_namespace, key, encoded)
        if any(row.bid and row.ask for row in result.puts):
            self.cache.put_json(self.quote_namespace, f"quoted:{feed}:{expiry or 'default'}", encoded)
            if expiry is None and result.expiry:
                self.cache.put_json(self.quote_namespace, f"quoted:{feed}:{result.expiry}", encoded)
        return result

    def _load(self, key: str, feed: str, token: str, expiry: date | None, now: datetime) -> PutSnapshot:
        issue = None
        if token:
            from quantdesk.option_opcalc import OpCalcError, load_opcalc_puts
            try:
                result = load_opcalc_puts(expiry, now, token, self.cache)
            except OpCalcError as exc:
                issue = str(exc)
            except Exception:
                log.warning("QQQ quote provider unavailable", exc_info=True)
                issue = "Options Profit Calculator could not supply the requested quotes."
            else:
                if any(row.bid and row.ask for row in result.puts):
                    return self._save(key, feed, expiry, result)
                issue = "The quote feed returned no two-sided market for this expiration."

        saved = None
        if not self.hosted and self.csv_path.is_file():
            from quantdesk.option_csv import load_csv_puts
            try:
                imported = load_csv_puts(self.csv_path, expiry, now)
            except (OSError, ValueError):
                imported = None
                issue = issue or "The saved QQQ quote CSV could not be read. Check the file and refresh."
            if imported and any(row.bid and row.ask for row in imported.puts):
                saved = imported
                prior = self._previous_quote(feed, imported.expiry, now)
                if prior and _newer_market(prior, imported, now):
                    saved = prior
                if imported.quote_as_of and imported.quote_as_of >= _latest_open(now):
                    if saved is imported:
                        saved.quote_fallback = bool(token)
                        saved.quote_issue = issue
                    else:
                        saved.quote_cached = saved.quote_fallback = True
                        saved.quote_issue = issue or "Showing a newer saved quote than the imported CSV."
                    return self._save(key, feed, expiry, saved)

        try:
            result = load_yahoo_puts(saved.expiry if saved is not None else expiry, now)
        except Exception:
            log.warning("QQQ Yahoo Finance provider unavailable", exc_info=True)
            result = PutSnapshot(fetched_at=now, warnings=["The Yahoo Finance QQQ chain is unavailable."])
        quoted = any(row.bid and row.ask for row in result.puts)
        if saved is not None and (not quoted or not _newer_market(result, saved, now, allow_equal=True)):
            saved.quote_cached = saved.quote_fallback = True
            missing = "No newer two-sided online market was available. Showing the saved quote."
            saved.quote_issue = f"{issue} {missing}" if issue else missing
            return self._save(key, feed, expiry, saved)
        if saved is not None and (result.quote_as_of or result.spot_as_of) < _latest_open(now):
            result.quote_fallback = True
            result.quote_issue = issue or "The latest online quote is from a previous session."
        if not quoted:
            cached = self._previous_quote(feed, expiry, now)
            if cached is not None:
                cached.quote_fallback = True
                cached.quote_cached = True
                cached.quote_issue = issue or "The provider returned no new two-sided market. Showing the saved quotes."
                if not cached.quote_as_of:
                    cached.quote_issue += " Saved " + cached.fetched_at.astimezone(EASTERN).strftime("%b %d, %H:%M ET") + "; provider quote time unavailable."
                return cached
            result.quote_setup_required = not token
        if issue:
            result.quote_fallback = True
            result.quote_issue = issue
            result.warnings.insert(0, issue + " Using Yahoo Finance as a fallback.")
        if result.puts:
            return self._save(key, feed, expiry, result)
        if result.expiry or not result.expirations:
            return self._fallback(key, result, feed, expiry)
        return result

    def snapshot(self, expiry: date | None = None, *, refresh: bool = False) -> PutSnapshot:
        now = datetime.now(UTC)
        local = now.astimezone(EASTERN)
        market_closed = local >= _regular_close(local.date()) + timedelta(minutes=15)
        token = option_quote_token()
        feed = sha256(token.encode()).hexdigest()[:16] if token else "yahoo"
        try:
            csv_version = 0 if self.hosted else self.csv_path.stat().st_mtime_ns
        except OSError:
            csv_version = 0
        key = f"v6:{feed}:{csv_version}:{local.date()}:{_latest_open(now).date()}:{market_closed}:{expiry or 'default'}"
        with self._lock:
            cached = self._cached(key, 15 if refresh else 180)
            if cached is not None:
                return cached
            # yfinance does not expose a timeout argument for option_chain().
            # Bound the UI wait and let at most two background requests populate
            # the cache. Repeat requests for the same expiry share one fetch.
            self._pending = {k: future for k, future in self._pending.items() if not future.done()}
            pending = self._pending.get(key)
            if pending is None:
                if len(self._pending) >= 2:
                    return self._fallback(key, PutSnapshot(fetched_at=now, warnings=["Other expirations are refreshing. Try again shortly."]), feed, expiry)
                pending = self._pool.submit(self._load, key, feed, token, expiry, now)
                self._pending[key] = pending
        try:
            return pending.result(timeout=RESPONSE_TIMEOUT)
        except TimeoutError:
            return self._fallback(key, PutSnapshot(fetched_at=now, warnings=["The QQQ provider is taking longer than usual. Refresh again shortly."]), feed, expiry)
