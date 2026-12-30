"""On-demand prices for the latest regular U.S. trading session."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from functools import partial
from math import isfinite
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, Field, computed_field

from backend.feed_http import market_client
from backend.hosted.quotes import QuoteCache
from backend.market.indicators import SECTORS, valid_ohlc, valid_price
from backend.market.sessions import EASTERN, OPEN, next_open, regular_close, session

INTERVAL = timedelta(minutes=5)
INDEX_EXTENSION = timedelta(minutes=15)
SECOND = timedelta(seconds=1)
FUNDS = ("spy", "qqq")
VOLATILITY = ("vix", "vxn")
INTRADAY_SYMBOLS = FUNDS + VOLATILITY


class Bar(BaseModel):
    date: datetime
    open: float
    high: float
    low: float
    value: float
    closing_print: bool = Field(default=False, exclude_if=lambda value: not value)


class Intraday(BaseModel):
    configured: bool = False
    source: str = "Tiingo"
    refresh_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    session: date | None = None
    previous_session: date | None = None
    bars: dict[str, list[Bar]] = Field(default_factory=lambda: {ticker: [] for ticker in FUNDS})
    previous_closes: dict[str, float] = Field(default_factory=dict)
    sectors: dict[str, float] = Field(default_factory=dict)
    sector_as_of: datetime | None = None
    warning: str | None = None

    @computed_field
    @property
    def equity_close(self) -> datetime | None:
        """End of the ETF session, including early closes, independent of feed delays."""
        return regular_close(self.session).astimezone(UTC) if self.session else None

    @computed_field
    @property
    def sector_at_close(self) -> bool:
        # A delayed closing auction can leave a recent intraday batch on screen.
        stamp = self.sector_as_of
        return bool(self.session and stamp and stamp.tzinfo and abs(stamp - regular_close(self.session)) <= SECOND)


class _AccessError(Exception):
    """Only local, credential-free messages may reach the dashboard."""


def _get(key: str, path: str, **params) -> list[dict]:
    # Don't forward credentials to a redirect or expose provider messages to the browser.
    try:
        response = market_client.get().get(
            "https://api.tiingo.com/" + path, params=params,
            headers={"Authorization": "Token " + key}, follow_redirects=False,
        )
        if response.status_code in (401, 403):
            raise _AccessError("Check your Tiingo API key and feed permissions.")
        if response.status_code == 429:
            raise _AccessError("Tiingo request limit reached.")
        response.raise_for_status()
        rows = response.json()
    except (httpx.HTTPError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _time(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is not None:
                return stamp.astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    return None


def _completed_bars(rows, opening: datetime, until: datetime) -> list[Bar]:
    bars = {}
    for stamp, o, h, low, close in rows:
        if (not stamp or stamp < opening or stamp > until - INTERVAL
                or (stamp - opening) % INTERVAL):
            continue
        if valid_ohlc(o, h, low, close):
            bars[stamp] = Bar(date=stamp, open=o, high=h, low=low, value=close)
    return [bars[stamp] for stamp in sorted(bars)]


def _bars(key: str, ticker: str, opening: datetime, until: datetime) -> tuple[list[Bar], None]:
    day = opening.date().isoformat()
    rows = _get(key, f"tiingo/equity/intraday/{ticker}/prices", startDate=day, endDate=day,
                resampleFreq="5min", afterHours="false", forceFill="false")
    prices = ((_time(r.get("date")), r.get("open"), r.get("high"), r.get("low"), r.get("close")) for r in rows)
    return _completed_bars(prices, opening, until), None


def _sector_moves(quotes, opening: datetime, now: datetime, started: float) -> tuple[dict[str, float], datetime | None]:
    returns, times = {}, []
    closing = regular_close(opening.date())
    # A quote can update while the request is in flight. After the bell only
    # Yahoo's regular-session fields are requested, never the latest IEX trade.
    received = now + timedelta(seconds=monotonic() - started)
    earliest = max(opening, received - 2 * INTERVAL)
    latest = min(received, closing)
    if now >= closing:
        earliest = closing - SECOND
        latest = min(received, closing + SECOND)
    for ticker, stamp, price, prior in quotes:
        if (isinstance(ticker, str) and ticker.upper() in SECTORS and valid_price(price) and valid_price(prior)
                and stamp and earliest <= stamp <= latest):
            returns[ticker.upper()] = (price / prior - 1) * 100
            times.append(stamp)
    # A partial batch would silently mix today's moves with yesterday's.
    return (returns, min(times)) if len(returns) == len(SECTORS) else ({}, None)


def _sectors(key: str, opening: datetime, now: datetime) -> tuple[dict[str, float], datetime | None]:
    started = monotonic()
    rows = _get(key, "iex/" + ",".join(SECTORS))
    quotes = ((r.get("ticker"), _time(r.get("timestamp")), r.get("tngoLast"), r.get("prevClose")) for r in rows)
    return _sector_moves(quotes, opening, now, started)


def _yahoo(path: str, **params) -> dict:
    return market_client.get().get(
        "https://query1.finance.yahoo.com/" + path,
        params={"range": "1d", "interval": "5m", "includePrePost": "false", **params},
        follow_redirects=False,
    ).raise_for_status().json()


def _epoch(value: object) -> datetime | None:
    if type(value) is int and 0 < value < 2**34:
        return datetime.fromtimestamp(value, UTC)
    return None


def _closing(ticker: str, equity_close: datetime) -> datetime:
    # Regular Cboe volatility dissemination runs 15 minutes past the ETF close.
    return equity_close + INDEX_EXTENSION if ticker in VOLATILITY else equity_close


def _continuous(bars: list[Bar], opening: datetime) -> bool:
    return all(not bar.closing_print and bar.date == opening + i * INTERVAL for i, bar in enumerate(bars))


def _complete(bars: list[Bar] | None, closing: datetime) -> bool:
    if not bars:
        return False
    opening = datetime.combine(closing.date(), OPEN, EASTERN)
    if bars[-1].closing_print:
        # VXN may report only an official index print after the regular ETF
        # session. A print cannot substitute for any of the regular intervals.
        bell = regular_close(closing.date())
        return (closing > bell and bars[-1].date == closing and len(bars) > 1
                and bell - INTERVAL <= bars[-2].date < closing - INTERVAL and _continuous(bars[:-1], opening))
    return bars[-1].date == closing - INTERVAL and _continuous(bars, opening)


def _combine_bars(saved: list[Bar], fresh: list[Bar]) -> list[Bar]:
    """Retain observed intervals across same-session gaps, preferring updated prices."""
    points = {bar.date: bar for bar in saved}
    points.update((bar.date, bar) for bar in fresh)
    bars = [points[stamp] for stamp in sorted(points)]
    if bars[-1].closing_print and len(bars) > 1 and bars[-2].date == bars[-1].date - INTERVAL:
        price = bars.pop().value
        bar = bars[-1]
        bars[-1] = bar.model_copy(update={"high": max(bar.high, price), "low": min(bar.low, price), "value": price})
    return bars


def _finished(data: Intraday, closing: datetime) -> bool:
    if data.session != closing.date() or data.warning:
        return False
    if data.source == "Yahoo Finance" and (not data.sector_as_of or abs(data.sector_as_of - closing) > SECOND):
        return False
    return all(_complete(data.bars.get(t), _closing(t, closing)) for t in INTRADAY_SYMBOLS)


def _yahoo_bars(ticker: str, opening: datetime, until: datetime) -> tuple[list[Bar], float | None]:
    try:
        symbol = ("^" if ticker in VOLATILITY else "") + ticker.upper()
        path = f"v8/finance/chart/{symbol}"
        data = _yahoo(path)["chart"]["result"][0]
        # On holidays Yahoo can return only metadata for the 1D index chart.
        # The wider feed still contains the latest session's five-minute bars.
        wider = (ticker in VOLATILITY and until >= opening + INTERVAL
                 and data["meta"]["symbol"] == symbol and not data.get("timestamp"))
        if wider:
            data = _yahoo(path, range="5d")["chart"]["result"][0]
        meta = data["meta"]
        if meta["symbol"] != symbol or meta["currency"] != "USD" or meta["dataGranularity"] != "5m":
            return [], None
        # The final quote may be a single trade or a still-forming bar.
        # Don't accept a partial interval even when the provider is delayed.
        last = _epoch(meta["regularMarketTime"])
        if not last or last < opening or last.astimezone(EASTERN).date() != opening.date():
            return [], None
        quote = data["indicators"]["quote"][0]
        prices = zip(map(_epoch, data["timestamp"]), quote["open"], quote["high"],
                     quote["low"], quote["close"], strict=True)
        equity_close = regular_close(opening.date())
        closing = _closing(ticker, equity_close)
        # The VXN chart sometimes stops at 16:00 with a single print at its
        # endpoint. That print is not a completed 16:00–16:05 interval.
        period = meta.get("currentTradingPeriod") or {}
        regular = period.get("regular") if isinstance(period, dict) else None
        end = _epoch(regular.get("end")) if isinstance(regular, dict) else None
        chart_end = equity_close if end == equity_close else closing
        bars = _completed_bars(prices, opening, min(until, chart_end, last + SECOND))
        # A regular closing auction can differ from the last 5-minute trade.
        # Yahoo sometimes stamps the official print one second past the bell.
        price = meta.get("regularMarketPrice")
        if bars and until >= closing and abs(last - closing) <= SECOND and valid_price(price):
            final = bars[-1]
            if final.date == closing - INTERVAL:
                final.value = price
                final.high = max(final.high, price)
                final.low = min(final.low, price)
            else:
                # ETFs and indices can both skip the final intervals. Preserve
                # the official point at its own time without filling the gaps.
                bars.append(Bar(date=closing.astimezone(UTC), open=price, high=price,
                                low=price, value=price, closing_print=True))
        # A wider chart's baseline predates the entire range. In that case
        # the dashboard uses only the exact previous session's daily close.
        prior = None if wider else meta.get("chartPreviousClose")
        return bars, prior if bars and valid_price(prior) else None
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return [], None


def _yahoo_sectors(opening: datetime, now: datetime) -> tuple[dict[str, float], datetime | None]:
    started = monotonic()
    try:
        batch = _yahoo("v7/finance/spark", symbols=",".join(SECTORS), indicators="quote")
        quotes = []
        for item in batch["spark"]["result"]:
            meta = item["response"][0]["meta"]
            if meta["symbol"] == item["symbol"] and meta["currency"] == "USD":
                quotes.append((meta["symbol"], _epoch(meta["regularMarketTime"]),
                               meta["regularMarketPrice"], meta["chartPreviousClose"]))
        return _sector_moves(quotes, opening, now, started)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return {}, None


Publish = Callable[[Intraday, str], None]


class _Batch:
    """Let concurrent visitors join a refresh, including quotes already sent."""

    def __init__(self):
        self.result = Future()
        self._lock = Lock()
        self._listeners: list[Publish] = []
        self._ready: list[tuple[Intraday, str]] = []

    def subscribe(self, publish: Publish):
        with self._lock:
            for data, symbol in self._ready:
                publish(data, symbol)
            self._listeners.append(publish)

    def publish(self, data: Intraday, symbol: str):
        with self._lock:
            self._ready.append((data, symbol))
            for notify in self._listeners:
                notify(data, symbol)


def _shareable(data: Intraday, opening: datetime, closing: datetime, now: datetime) -> bool:
    """Never promote a failed refresh, a previous session or an unfinished bar."""
    if not data.configured or data.warning or data.source != "Yahoo Finance" or data.session != opening.date():
        return False
    if data.bars.keys() != set(INTRADAY_SYMBOLS) or not data.previous_closes.keys() <= data.bars.keys():
        return False
    if not all(map(valid_price, data.previous_closes.values())):
        return False
    if data.sectors.keys() != SECTORS.keys() or not all(map(isfinite, data.sectors.values())) or not data.sector_as_of:
        return False
    live = now < closing
    if live:
        if not max(opening, now - 2 * INTERVAL) <= data.sector_as_of <= min(closing, now + INTERVAL):
            return False
    elif now < closing + INDEX_EXTENSION or not _finished(data, closing):
        return False
    for ticker, bars in data.bars.items():
        until = min(now, _closing(ticker, closing))
        if live and not _continuous(bars, opening):
            return False
        if live and ticker in FUNDS and (not bars or bars[-1].date <= until - 2 * INTERVAL):
            return False
        last = opening - INTERVAL
        for bar in bars:
            if bar.closing_print:
                if (live or bar is not bars[-1] or bar.date != until
                        or last < opening or last >= until - INTERVAL
                        or not valid_price(bar.value) or not bar.open == bar.high == bar.low == bar.value):
                    return False
                break
            if (not last < bar.date <= until - INTERVAL or (bar.date - opening) % INTERVAL
                    or not valid_ohlc(bar.open, bar.high, bar.low, bar.value)):
                return False
            last = bar.date
    return True


class _Feed:
    """One shared refresh per process, including failures and manual reloads."""

    def __init__(self):
        self._lock = Lock()
        self._snapshot = Intraday()
        self._slot: datetime | None = None

    def _refresh(self, now: datetime | None, prices, sectors, source: str, publish: Publish | None,
                 cache: QuoteCache | None = None) -> Intraday:
        now = now or datetime.now(UTC)
        opening, closing = session(now)
        index_close = closing + INDEX_EXTENSION
        live = now < closing
        previous = self._snapshot
        # Align to exchange bars, not request times. A second tab may poll
        # a fraction of a second earlier than the first tab in the next slot.
        # Late or unavailable providers do not need 5-minute retries overnight.
        hourly = now >= index_close + timedelta(hours=1)
        slot = now.replace(minute=0, second=0, microsecond=0) if hourly else now - (now - opening) % INTERVAL
        if self._slot == slot and previous.refresh_at and previous.refresh_at > now:
            return previous
        if now >= index_close and _finished(previous, closing):
            return previous
        retry = slot + (timedelta(hours=1) if hourly else INTERVAL)
        reopen = next_open(now) if now >= index_close else None
        needs_sectors = live or source == "Yahoo Finance"
        sector_close = not live and previous.sector_as_of and abs(previous.sector_as_of - closing) <= SECOND

        previous_open, _ = session(opening - INTERVAL)
        data = Intraday(configured=True, source=source, session=opening.date(), previous_session=previous_open.date())
        until = min(closing, now)
        # Completed sessions are reusable through weekends. During trading,
        # the exchange interval is part of the key even if a TTL expires late.
        cache_slot = min(slot, index_close)
        if cache:
            raw = cache.get(cache_slot)
            if raw:
                try:
                    hit = Intraday.model_validate_json(raw, strict=True)
                    if (hit.previous_session == data.previous_session and _shareable(hit, opening, closing, now)
                            and (previous.session != hit.session or all(
                                not saved or (hit.bars[t] and hit.bars[t][-1].date >= saved[-1].date)
                                for t, saved in previous.bars.items()
                            ))):
                        # Cache entries from older workers may have no deadline.
                        hit.refresh_at = reopen or retry
                        self._snapshot, self._slot = hit, cache_slot
                        return hit
                except (TypeError, ValueError, OverflowError):
                    pass
        with ThreadPoolExecutor(max_workers=5) as pool:
            pending = {}
            for ticker in INTRADAY_SYMBOLS:
                # Cboe's last bars arrive later than the ETFs. Only retry
                # incomplete charts after the bell, never a finished session.
                saved = previous.bars.get(ticker)
                end = _closing(ticker, closing)
                if now >= end and _complete(saved, end):
                    data.bars[ticker] = saved
                    if ticker in previous.previous_closes:
                        data.previous_closes[ticker] = previous.previous_closes[ticker]
                    if publish:
                        publish(data, ticker)
                    continue
                loader = _yahoo_bars if ticker in VOLATILITY else prices
                pending[pool.submit(loader, ticker, opening, min(now, end))] = ticker
            if sector_close:
                data.sectors, data.sector_as_of = previous.sectors, previous.sector_as_of
                if publish:
                    publish(data, "sectors")
            elif needs_sectors:
                pending[pool.submit(sectors, opening, now)] = "sectors"
            for task in as_completed(pending):
                ticker = pending[task]
                try:
                    if ticker == "sectors":
                        data.sectors, data.sector_as_of = task.result()
                        # Bridge a delayed closing auction with the last valid
                        # batch only while it still meets the live age limit.
                        if (not live and not data.sectors and previous.session == data.session
                                and previous.sector_as_of and now - 2 * INTERVAL <= previous.sector_as_of < closing):
                            data.sectors, data.sector_as_of = previous.sectors, previous.sector_as_of
                        if publish and data.sectors:
                            publish(data, ticker)
                        continue
                    bars, prior = task.result()
                except _AccessError as exc:
                    data.warning = str(exc)
                    continue
                # A lagging provider must not roll the chart back a bar.
                saved = previous.bars.get(ticker) if previous.session == data.session else None
                if saved:
                    if not bars or bars[-1].date < saved[-1].date:
                        # A lagging batch can still repair an earlier gap.
                        bars = _combine_bars(bars, saved) if bars else saved
                        prior = previous.previous_closes.get(ticker, prior)
                    else:
                        bars = _combine_bars(saved, bars)
                        prior = prior or previous.previous_closes.get(ticker)
                if prior is not None:
                    data.previous_closes[ticker] = prior
                data.bars[ticker] = bars
                if publish and bars:
                    publish(data, ticker)

        if not data.warning and until >= opening + INTERVAL and any(
            not bars or bars[-1].date <= until - 2 * INTERVAL or not _continuous(bars, opening)
            for bars in (data.bars[t] for t in FUNDS)
        ):
            data.warning = f"{source} candles may be delayed or unavailable."
        elif not data.warning and needs_sectors and not data.sectors:
            data.warning = "Intraday sector prices unavailable."
        data.refresh_at = retry
        if reopen:
            data.refresh_at = reopen if _finished(data, closing) else min(retry, reopen)
        self._snapshot = data
        self._slot = slot
        if cache and _shareable(data, opening, closing, now):
            cache.set(cache_slot, data.model_dump_json(), ttl=300 if live else 4 * 86400)
            self._slot = cache_slot
        return data


class TiingoFeed(_Feed):
    def __init__(self):
        super().__init__()
        self._credential: int | None = None

    def read(self, key: str, now: datetime | None = None, *, publish: Publish | None = None) -> Intraday:
        with self._lock:
            # Keep only a process-local change detector, never the API key.
            if self._credential != hash(key):
                self._credential = hash(key)
                self._snapshot = Intraday()
                self._slot = None
            if not key:
                return self._snapshot
            return self._refresh(now, partial(_bars, key), partial(_sectors, key), "Tiingo", publish)


class YahooFeed(_Feed):
    def __init__(self, cache: QuoteCache | None = None):
        super().__init__()
        self._cache = cache
        self._joining = Lock()
        self._batches: dict[int, _Batch] = {}

    def read(self, now: datetime | None = None, *, publish: Publish | None = None) -> Intraday:
        now = now or datetime.now(UTC)
        slot = int(now.timestamp() // INTERVAL.total_seconds())
        with self._joining:
            owner = slot not in self._batches
            if owner:
                self._batches[slot] = _Batch()
            batch = self._batches[slot]
        if publish:
            batch.subscribe(publish)
        if not owner:
            return batch.result.result()
        try:
            with self._lock:
                data = self._refresh(now, _yahoo_bars, _yahoo_sectors, "Yahoo Finance", batch.publish, self._cache)
            batch.result.set_result(data)
            return data
        except Exception as exc:
            batch.result.set_exception(exc)
            raise
        finally:
            with self._joining:
                del self._batches[slot]
