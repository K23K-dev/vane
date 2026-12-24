from __future__ import annotations

import logging
import math
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Generic

from backend.cache import DiskCache
from backend.market.sessions import EASTERN, OPEN, regular_close
from backend.options import opcalc
from backend.options.chain import (
    YAHOO_SOURCE,
    CallRow,
    CallSnapshot,
    OptionRow,
    OptionSnapshot,
    PutRow,
    PutSnapshot,
    Side,
    SnapshotT,
    default_expiry,
    in_strike_range,
    normalize_ticker,
    occ_prefix,
    occ_symbol,
    options_close,
    quote_count,
    quote_number,
    sorted_strikes,
)
from backend.settings import is_hosted, option_quote_token

if TYPE_CHECKING:
    from backend.yahoo_client import Ticker

RESPONSE_TIMEOUT = 15
SAVED_CHAIN_SECONDS = 15 * 60
_MAX_FETCHES = 4
_pool = ThreadPoolExecutor(max_workers=_MAX_FETCHES, thread_name_prefix="option-quotes")
_slots = threading.BoundedSemaphore(_MAX_FETCHES)
log = logging.getLogger(__name__)


def _feed_key(token: str) -> str:
    return sha256(token.encode()).hexdigest()[:16] if token else "yahoo"


def _timestamp(value: object) -> datetime | None:
    from pandas import isna

    if isinstance(value, datetime) and not isna(value) and value.tzinfo:
        return value.astimezone(UTC)
    epoch = quote_number(value, positive=True)
    if epoch is not None:
        try:
            return datetime.fromtimestamp(epoch, UTC)
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _rows(
    records: list[dict], spot: float | None, expiry: date, now: datetime, ticker: str = "QQQ", side: Side = "put",
) -> list[OptionRow]:
    result = []
    prefix = occ_prefix(ticker, expiry, side)
    row_type = CallRow if side == "call" else PutRow
    for raw in records:
        strike = quote_number(raw.get("strike"), positive=True)
        if strike is None or not in_strike_range(strike, spot, side):
            continue
        symbol = occ_symbol(prefix, strike)
        if (symbol is None or raw.get("contractSymbol") != symbol
                or raw.get("contractSize") != "REGULAR" or raw.get("currency") != "USD"):
            continue
        bid = quote_number(raw.get("bid"), positive=True)
        ask = quote_number(raw.get("ask"), positive=True)
        if bid is not None and ask is not None and bid > ask:
            bid = ask = None
        iv = quote_number(raw.get("impliedVolatility"), positive=True)
        # Unquoted Yahoo rows can contain placeholder IVs, including powers of two.
        if not bid or not ask or iv is None or iv <= 0.0001:
            iv = None
        last_trade = _timestamp(raw.get("lastTradeDate"))
        if last_trade is not None and last_trade > now:
            last_trade = None
        result.append(row_type(
            symbol=symbol, strike=strike, bid=bid, ask=ask, iv=iv,
            volume=quote_count(raw.get("volume")), open_interest=quote_count(raw.get("openInterest")),
            last_price=quote_number(raw.get("lastPrice"), positive=True) if last_trade else None,
            last_trade_at=last_trade,
        ))
    return sorted_strikes(result)


def _american_put(spot: float, strike: float, years: float, vol: float, rate: float, dividend: float) -> float:
    # A recombining Jarrow-Rudd tree has valid probabilities even for very low IV.
    steps = 64
    dt = years / steps
    drift = (rate - dividend - vol * vol / 2) * dt
    jump = vol * math.sqrt(dt)
    down = math.exp(drift - jump)
    ratio = math.exp(2 * jump)
    discount_half = math.exp(-rate * dt) / 2
    lowest = spot * down ** steps
    prices = [lowest * ratio ** i for i in range(steps + 1)]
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


def _estimate_trade_ivs(snapshot: PutSnapshot, instrument: Ticker) -> None:
    from backend.yahoo_client import Ticker

    if not snapshot.expiry or snapshot.dte is None or snapshot.dte > 90:
        return
    settle = regular_close(snapshot.expiry).astimezone(UTC)
    earliest = snapshot.fetched_at - timedelta(days=8)
    latest = min(settle, snapshot.fetched_at)
    # _rows keeps provider IV only on usable two-sided quotes. The chain and
    # pinned bids use that IV directly, so a trade estimate would go unused.
    candidates = [
        row for row in snapshot.puts
        if row.iv is None and row.last_price is not None and 0 < row.last_price < row.strike
        and row.last_trade_at and earliest < row.last_trade_at < latest
    ]
    if not candidates:
        return
    minutes = instrument.history(period="5d", interval="1m", prepost=True, actions=False,
                                 auto_adjust=False, timeout=8, raise_errors=True)
    closes = {stamp.to_pydatetime().astimezone(UTC): value for stamp, value in minutes["Close"].items()}
    matched = []
    for row in candidates:
        trade_minute = row.last_trade_at.replace(second=0, microsecond=0)
        if trade_minute not in closes:
            continue
        # The current bar can contain underlying trades later than the option execution.
        # Require consecutive exact minutes and take only the completed bar.
        minute_spot = quote_number(closes.get(trade_minute - timedelta(minutes=1)), positive=True)
        if minute_spot is not None:
            matched.append((row, minute_spot))
    if not matched:
        return
    distributions = instrument.history(period="2y", interval="1d", actions=True,
                                       auto_adjust=False, timeout=8, raise_errors=True)
    if distributions.empty:
        return
    bills = Ticker("^IRX").history(period="1mo", interval="1d", auto_adjust=False,
                                   actions=False, timeout=8, raise_errors=True)
    history_start = distributions.index.min().date()
    payments = [(stamp.date(), value) for stamp, value in distributions["Dividends"].items() if value > 0]
    rates = sorted((stamp.date(), value) for stamp, value in bills["Close"].items() if quote_number(value) is not None)
    for row, minute_spot in matched:
        trade = row.last_trade_at
        trade_day = trade.astimezone(EASTERN).date()
        year_ago = trade_day - timedelta(days=365)
        week_ago = trade_day - timedelta(days=7)
        rate = next((value / 100 for day, value in reversed(rates) if week_ago <= day < trade_day), None)
        if rate is None or history_start > year_ago:
            continue
        # Ex-dividend dates and payments through the trade day only.
        dividend = sum(value for day, value in payments if year_ago < day <= trade_day) / minute_spot
        days = (settle - trade).total_seconds() / 86400
        estimate = _implied_vol(minute_spot, row.strike, days, row.last_price, rate, dividend)
        if estimate is not None:
            row.trade_iv_estimate = estimate
            row.trade_spot = minute_spot
            row.trade_dte = round(days, 6)
            row.trade_rate = rate
            row.trade_dividend = dividend
    if any(row.trade_iv_estimate is not None for row in candidates):
        snapshot.warnings.append(f"Last-trade IV estimates use the preceding {snapshot.ticker} minute close, a 64-step American "
                                 "put model, the prior 13-week Treasury bill close as a rate proxy, and trailing "
                                 "cash dividends through the trade date.")


def _failure(model: type[SnapshotT], ticker: str, now: datetime, issue: str) -> SnapshotT:
    return model(ticker=ticker, fetched_at=now, quote_issue=issue, warnings=[issue])


def load_yahoo_puts(requested: date | None, now: datetime, ticker: str = "QQQ") -> PutSnapshot:
    return _load_yahoo(PutSnapshot, requested, now, ticker)


def load_yahoo_calls(requested: date | None, now: datetime, ticker: str = "QQQ") -> CallSnapshot:
    return _load_yahoo(CallSnapshot, requested, now, ticker)


def _load_yahoo(model: type[SnapshotT], requested: date | None, now: datetime, ticker: str) -> SnapshotT:
    from backend.yahoo_client import Ticker

    today = now.astimezone(EASTERN).date()
    instrument = Ticker(ticker)
    dates = sorted({date.fromisoformat(value) for value in instrument.options})
    dates = [day for day in dates if now < options_close(day, ticker)]
    if not dates:
        return _failure(model, ticker, now, f"Yahoo returned no upcoming options for {ticker}. "
                        "Check the ticker or try another U.S. stock or ETF.")
    snapshot = model(ticker=ticker, fetched_at=now, expirations=dates)
    if requested is not None and requested not in dates:
        snapshot.warnings.append(f"This expiration is unavailable for {ticker}. Select another listed expiration.")
        return snapshot
    selected = requested or default_expiry(dates, today)
    snapshot.expiry = selected
    snapshot.dte = (selected - today).days
    try:
        chain = instrument.option_chain(selected.isoformat())
    except Exception:
        log.warning("%s expiration %s unavailable", ticker, selected, exc_info=True)
        snapshot.warnings.append(f"The selected {ticker} chain is temporarily unavailable. Other expirations may have data.")
        return snapshot
    table = chain.calls if model.side == "call" else chain.puts
    if table is None:
        snapshot.warnings.append(f"Yahoo returned no {ticker} {model.side}s for this expiration. Other expirations may have data.")
        return snapshot
    quote = chain.underlying or {}
    if quote.get("symbol") != ticker or quote.get("currency") != "USD":
        snapshot.warnings.append(f"Yahoo did not return a matching USD quote for {ticker}.")
        return snapshot
    asset_type = quote.get("quoteType")
    if asset_type not in (None, "ETF", "EQUITY"):
        snapshot.warnings.append(f"{ticker} is not a supported U.S. stock or ETF.")
        return snapshot
    snapshot.asset_type = asset_type
    snapshot.spot = quote_number(quote.get("regularMarketPrice"), positive=True)
    snapshot.spot_as_of = _timestamp(quote.get("regularMarketTime"))
    snapshot.rows.extend(_rows(table.to_dict("records"), snapshot.spot, selected, now, ticker, model.side))
    if not snapshot.spot or not snapshot.spot_as_of:
        snapshot.warnings.append(f"The {ticker} regular-session price or its timestamp is missing.")
    if not snapshot.rows:
        snapshot.warnings.append(f"No standard {ticker} {model.side}s were returned in the selected strike range.")
    elif not snapshot.has_quotes():
        snapshot.warnings.append("Yahoo returned no two-sided quotes in this strike range. Last trades are historical.")
    else:
        snapshot.warnings.append("Yahoo does not timestamp the bid and ask. Check a current broker quote before trading.")
    if isinstance(snapshot, PutSnapshot):
        try:
            _estimate_trade_ivs(snapshot, instrument)
        except Exception:
            log.warning("%s historical volatility inputs unavailable", ticker, exc_info=True)
            snapshot.warnings.append("The minute price or Treasury input for historical IV estimates is unavailable.")
    return snapshot


class OptionMonitor(Generic[SnapshotT]):
    model: type[SnapshotT]

    def __init__(self, cache: DiskCache, ticker: str = "QQQ") -> None:
        self.cache = cache
        self.ticker = normalize_ticker(ticker)
        self.side = self.model.side
        self.quote_namespace = f"{self.ticker.lower()}-{self.side}s" + ("-hosted" if is_hosted() else "")
        self._lock = threading.Lock()
        self._pending: dict[str, Future[SnapshotT]] = {}

    def _validate_snapshot(self, result: OptionSnapshot, expiry: date | None = None) -> SnapshotT:
        if not isinstance(result, self.model) or result.ticker != self.ticker:
            raise ValueError(f"Unexpected {self.side} snapshot for {self.ticker}")
        if result.rows and (not result.expiry or (expiry and result.expiry != expiry)):
            raise ValueError(f"Unexpected expiration for {self.ticker} {self.side}s")
        if result.expiry:
            prefix = occ_prefix(self.ticker, result.expiry, self.side)
            if any(row.symbol != occ_symbol(prefix, row.strike) for row in result.rows):
                raise ValueError(f"Unexpected contract in {self.ticker} {self.side} snapshot")
        return result

    def _cached(self, key: str, age_seconds: int, expiry: date | None = None) -> SnapshotT | None:
        raw = self.cache.get_bytes(self.quote_namespace, key, max_age_seconds=age_seconds)
        if not raw:
            return None
        try:
            snapshot = self.model.model_validate_json(raw)
            # Require an explicit provider and side so an old cache cannot inherit model defaults.
            if not {"source", f"{self.side}s"} <= snapshot.model_fields_set:
                return None
            if snapshot.source not in (YAHOO_SOURCE, opcalc.SOURCE):
                return None
            return self._validate_snapshot(snapshot, expiry)
        except ValueError:
            return None

    def _retire_expiry(self, feed: str, expiry: date, now: datetime) -> None:
        # Clear only matching entries. An explicit contract may also be the
        # saved default, and both the preview and outage fallback can reuse it.
        for requested in (expiry, None):
            for key in (self._session_key(now, feed, requested), f"quoted:{feed}:{requested or 'default'}"):
                cached = self._cached(key, 7 * 86400, expiry)
                if cached and cached.expiry == expiry and cached.fetched_at <= now:
                    self.cache.put_bytes(self.quote_namespace, key, b"")

    def _previous_quote(self, feed: str, expiry: date | None, now: datetime) -> SnapshotT | None:
        cached = self._cached(f"quoted:{feed}:{expiry or 'default'}", 7 * 86400, expiry)
        if not cached or not cached.expiry or not cached.has_quotes():
            return None
        observed = cached.quote_as_of or cached.fetched_at
        if (observed > now or now - observed > timedelta(days=7)
                or now >= options_close(cached.expiry, self.ticker)):
            return None
        cached.dte = (cached.expiry - now.astimezone(EASTERN).date()).days
        cached.expirations = [day for day in cached.expirations if now < options_close(day, self.ticker)]
        return cached

    def _fallback(self, key: str, result: SnapshotT, feed: str, expiry: date | None) -> SnapshotT:
        cached = self._previous_quote(feed, expiry, result.fetched_at) or self._cached(key, 12 * 3600, expiry)
        if cached is not None and (result.expiry is None or cached.expiry == result.expiry):
            cached.quote_fallback = True
            cached.quote_cached = True
            cached.quote_issue = "Showing a cached snapshot. " + result.warnings[0]
            cached.warnings.insert(0, cached.quote_issue)
            return cached
        return result

    def _save(self, key: str, feed: str, expiry: date | None, result: SnapshotT) -> SnapshotT:
        encoded = result.model_dump_json().encode()
        self.cache.put_bytes(self.quote_namespace, key, encoded)
        if result.has_quotes():
            self.cache.put_bytes(self.quote_namespace, f"quoted:{feed}:{expiry or 'default'}", encoded)
            if expiry is None and result.expiry:
                self.cache.put_bytes(self.quote_namespace, f"quoted:{feed}:{result.expiry}", encoded)
        return result

    def _load(self, key: str, feed: str, token: str, expiry: date | None, now: datetime) -> SnapshotT:
        issue = None
        unlisted = None
        if token:
            try:
                load = opcalc.load_opcalc_calls if self.side == "call" else opcalc.load_opcalc_puts
                result = self._validate_snapshot(load(expiry, now, token, self.cache, self.ticker), expiry)
            except opcalc.OpCalcError as exc:
                issue = str(exc)
            except Exception:
                log.warning("%s quote provider unavailable", self.ticker, exc_info=True)
                issue = f"Options Profit Calculator could not supply the requested {self.ticker} quotes."
            else:
                if result.has_quotes():
                    return self._save(key, feed, expiry, result)
                if expiry and result.expirations and expiry not in result.expirations:
                    unlisted = result
                issue = "The quote feed returned no two-sided market for this expiration."

        try:
            yahoo = load_yahoo_calls if self.side == "call" else load_yahoo_puts
            result = self._validate_snapshot(yahoo(expiry, now, self.ticker), expiry)
        except Exception:
            log.warning("%s Yahoo Finance provider unavailable", self.ticker, exc_info=True)
            result = _failure(self.model, self.ticker, now, f"The Yahoo Finance {self.ticker} chain is unavailable. "
                              "Check the ticker or try again later.")
        if not result.has_quotes():
            # A confirmed removal takes precedence over a saved quote, even if
            # the other provider is offline. A default can also change dates.
            if unlisted and not result.expirations:
                result = unlisted
            if expiry and result.expirations and expiry not in result.expirations:
                self._retire_expiry(feed, expiry, now)
                result.quote_issue = result.warnings[0] if result.warnings else "This expiration is unavailable."
                return result
            cached = self._previous_quote(feed, result.expiry or expiry, now)
            if cached is not None and (not result.expirations or cached.expiry in result.expirations):
                if result.expirations:
                    cached.expirations = result.expirations
                cached.quote_fallback = True
                cached.quote_cached = True
                cached.quote_issue = issue or "The provider returned no new two-sided market. Showing the saved quotes."
                if not cached.quote_as_of:
                    cached.quote_issue += " Saved " + cached.fetched_at.astimezone(EASTERN).strftime("%b %d, %H:%M ET") + "; provider quote time unavailable."
                return cached
            result.quote_setup_required = not token and bool(result.rows)
            if not result.rows:
                if not result.warnings:
                    result.warnings.append(f"Yahoo returned no {self.side}s for {self.ticker}.")
                result.quote_issue = result.warnings[0]
        if issue:
            result.quote_fallback = True
            result.quote_issue = f"{issue} {result.quote_issue}" if result.quote_issue else issue
            result.warnings.insert(0, issue + " Using Yahoo Finance as a fallback.")
        if result.rows:
            return self._save(key, feed, expiry, result)
        if result.expiry or not result.expirations:
            return self._fallback(key, result, feed, expiry)
        return result

    def _session_key(self, now: datetime, feed: str, expiry: date | None) -> str:
        local = now.astimezone(EASTERN)
        # Refresh at the open and drop same-day expirations at the option close.
        session = "pre" if local.time() < OPEN else "regular"
        if local >= options_close(local.date(), self.ticker):
            session = "post"
        # Rebuild pre-analytics OPC snapshots from the existing shared raw chain.
        version = "v7" if feed == "yahoo" else "v8"
        return f"{version}:{feed}:{local.date()}:{session}:{expiry or 'default'}"

    def saved_snapshot(self, expiry: date | None = None) -> SnapshotT | None:
        """Read a recent session snapshot without joining or starting a provider request."""
        now = datetime.now(UTC)
        token = option_quote_token()
        feed = _feed_key(token)
        source = opcalc.SOURCE if token else YAHOO_SOURCE
        best = None
        # A default load can also satisfy a pinned expiry if the contracts match.
        # Use atomic reads without the refresh lock or the older outage fallback.
        for requested in ((expiry, None) if expiry else (None,)):
            key = self._session_key(now, feed, requested)
            cached = self._cached(key, SAVED_CHAIN_SECONDS, expiry)
            if (not cached or not cached.rows or not cached.expiry or cached.source != source
                    or not 0 <= (now - cached.fetched_at).total_seconds() <= SAVED_CHAIN_SECONDS
                    or self._session_key(cached.fetched_at, feed, requested) != key):
                continue
            cached.expirations = [day for day in cached.expirations if now < options_close(day, self.ticker)]
            if cached.expiry not in cached.expirations:
                continue
            if best is None or cached.fetched_at > best.fetched_at:
                best = cached
        if best is not None:
            best.quote_cached = True
            best.dte = (best.expiry - now.astimezone(EASTERN).date()).days
        return best

    def snapshot(self, expiry: date | None = None, *, refresh: bool = False) -> SnapshotT:
        now = datetime.now(UTC)
        token = option_quote_token()
        feed = _feed_key(token)
        key = self._session_key(now, feed, expiry)
        with self._lock:
            cached = self._cached(key, 15 if refresh else 180, expiry)
            # A shared chain may have been seconds from expiry when we saved this view.
            if cached is not None and (not cached.refresh_after or now < cached.refresh_after):
                return cached
            # yfinance does not expose a timeout argument for option_chain().
            # Coalesce repeats and cap both per-ticker and total work, including
            # requests still running after the browser's wait has expired.
            self._pending = {k: future for k, future in self._pending.items() if not future.done()}
            pending = self._pending.get(key)
            if pending is None:
                if len(self._pending) >= 2 or not _slots.acquire(blocking=False):
                    busy = _failure(self.model, self.ticker, now, "Other quotes are refreshing. Try again shortly.")
                    return self._fallback(key, busy, feed, expiry)
                try:
                    # Vercel's Runtime Cache is bound to the request context.
                    pending = _pool.submit(copy_context().run, self._load, key, feed, token, expiry, now)
                except RuntimeError:
                    _slots.release()
                    raise
                pending.add_done_callback(lambda _: _slots.release())
                self._pending[key] = pending
        try:
            return pending.result(timeout=RESPONSE_TIMEOUT)
        except TimeoutError:
            slow = _failure(self.model, self.ticker, now,
                            f"The {self.ticker} provider is taking longer than usual. Refresh again shortly.")
            return self._fallback(key, slow, feed, expiry)


class PutMonitor(OptionMonitor[PutSnapshot]):
    model = PutSnapshot


class CallMonitor(OptionMonitor[CallSnapshot]):
    model = CallSnapshot
