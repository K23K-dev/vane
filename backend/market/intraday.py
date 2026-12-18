"""On-demand prices for the latest regular U.S. trading session."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from math import isfinite
from threading import Lock
from time import monotonic

import httpx
from dateutil.easter import easter
from pydantic import BaseModel, Field

from backend.feed_http import market_client
from backend.hosted.quotes import QuoteCache
from backend.market.indicators import EASTERN, SECTORS
from backend.options.chain import regular_close

INTERVAL = timedelta(minutes=5)
DAY = timedelta(days=1)
FUNDS = ("spy", "qqq")
VOLATILITY = ("vix", "vxn")


class Bar(BaseModel):
    date: datetime
    open: float
    high: float
    low: float
    value: float


class Intraday(BaseModel):
    configured: bool = False
    source: str = "Tiingo"
    session: date | None = None
    previous_session: date | None = None
    bars: dict[str, list[Bar]] = Field(default_factory=lambda: {ticker: [] for ticker in FUNDS})
    previous_closes: dict[str, float] = Field(default_factory=dict)
    sectors: dict[str, float] = Field(default_factory=dict)
    sector_as_of: datetime | None = None
    warning: str | None = None


def _trading_day(day: date) -> bool:
    # Recurring NYSE closures. A Saturday New Year's Day is not observed on Friday.
    # https://www.nyse.com/markets/hours-calendars
    weekday = day.weekday()
    if weekday >= 5:
        return False
    if weekday == 0 and (
        (day.month in (1, 2) and 15 <= day.day <= 21)
        or (day.month == 5 and day.day >= 25) or (day.month == 9 and day.day <= 7)
    ):
        return False
    if day.month == 11 and weekday == 3 and 22 <= day.day <= 28:
        return False
    if day == easter(day.year) - 2 * DAY or day == date(2025, 1, 9):
        return False
    for month, number in ((1, 1), (6, 19), (7, 4), (12, 25)):
        holiday = date(day.year, month, number)
        if holiday.weekday() == 5 and month != 1:
            holiday -= DAY
        elif holiday.weekday() == 6:
            holiday += DAY
        if day == holiday:
            return False
    return True


def _session(now: datetime) -> tuple[datetime, datetime]:
    local = now.astimezone(EASTERN)
    day = local.date() if local.time() >= time(9, 30) else local.date() - DAY
    while not _trading_day(day):
        day -= DAY
    return datetime.combine(day, time(9, 30), EASTERN), regular_close(day)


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


def _price(value: object) -> bool:
    return type(value) in (int, float) and value > 0 and isfinite(value)


def _completed_bars(rows, opening: datetime, until: datetime) -> list[Bar]:
    bars = {}
    for stamp, o, h, low, close in rows:
        if (not stamp or stamp < opening or stamp > until - INTERVAL
                or (stamp - opening) % INTERVAL):
            continue
        if all(map(_price, (o, h, low, close))) and low <= min(o, close) <= max(o, close) <= h:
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
    # A quote can update while the request is in flight.
    received = now + timedelta(seconds=monotonic() - started)
    if received >= regular_close(opening.date()):
        return {}, None
    for ticker, stamp, price, prior in quotes:
        if (isinstance(ticker, str) and ticker.upper() in SECTORS and _price(price) and _price(prior)
                and stamp and max(opening, received - 2 * INTERVAL) <= stamp <= received):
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


def _yahoo_bars(ticker: str, opening: datetime, until: datetime) -> tuple[list[Bar], float | None]:
    try:
        symbol = ("^" if ticker in VOLATILITY else "") + ticker.upper()
        data = _yahoo(f"v8/finance/chart/{symbol}")["chart"]["result"][0]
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
        bars = _completed_bars(prices, opening, min(until, last + timedelta(seconds=1)))
        # The live chart can arrive before the daily summary, or the daily
        # provider may still be missing the previous session.
        prior = meta.get("chartPreviousClose")
        return bars, prior if bars and _price(prior) else None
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


def _shareable(data: Intraday, opening: datetime, until: datetime, live: bool) -> bool:
    """Never promote a failed refresh, a previous session or an unfinished bar."""
    if not data.configured or data.warning or data.source != "Yahoo Finance" or data.session != opening.date():
        return False
    if data.bars.keys() != {*FUNDS, *VOLATILITY} or not data.previous_closes.keys() <= data.bars.keys():
        return False
    if not all(map(_price, data.previous_closes.values())):
        return False
    if live:
        if (data.sectors.keys() != SECTORS.keys() or not all(map(isfinite, data.sectors.values()))
                or not data.sector_as_of or not max(opening, until - 2 * INTERVAL) <= data.sector_as_of < until + INTERVAL):
            return False
    elif data.sectors or data.sector_as_of:
        return False
    for ticker, bars in data.bars.items():
        if (ticker in FUNDS or not live) and (not bars or bars[-1].date <= until - 2 * INTERVAL):
            return False
        last = opening - INTERVAL
        for bar in bars:
            if (not last < bar.date <= until - INTERVAL or (bar.date - opening) % INTERVAL
                    or not all(map(_price, (bar.open, bar.high, bar.low, bar.value)))
                    or not bar.low <= min(bar.open, bar.value) <= max(bar.open, bar.value) <= bar.high):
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
        opening, closing = _session(now)
        live = now < closing
        previous = self._snapshot
        # Align to exchange bars, not request times. A second tab may poll
        # a fraction of a second earlier than the first tab in the next slot.
        slot = now - (now - opening) % INTERVAL
        if self._slot == slot:
            return previous
        if not live and self._slot == closing and all(
            previous.bars.get(t) and previous.bars[t][-1].date == closing - INTERVAL
            for t in (*FUNDS, *VOLATILITY)
        ):
            return previous

        previous_open, _ = _session(opening - INTERVAL)
        data = Intraday(configured=True, source=source, session=opening.date(), previous_session=previous_open.date())
        until = min(closing, now)
        # Completed sessions are reusable through weekends. During trading,
        # the exchange interval is part of the key even if a TTL expires late.
        cache_slot = min(slot, closing)
        if cache:
            raw = cache.get(cache_slot)
            if raw:
                try:
                    hit = Intraday.model_validate_json(raw, strict=True)
                    if (hit.previous_session == data.previous_session and _shareable(hit, opening, until, live)
                            and (previous.session != hit.session or all(
                                not saved or (hit.bars[t] and hit.bars[t][-1].date >= saved[-1].date)
                                for t, saved in previous.bars.items()
                            ))):
                        self._snapshot, self._slot = hit, cache_slot
                        return hit
                except (TypeError, ValueError, OverflowError):
                    pass
        with ThreadPoolExecutor(max_workers=5) as pool:
            pending = {}
            for ticker in (*FUNDS, *VOLATILITY):
                # Cboe's last bars arrive later than the ETFs. Only retry
                # incomplete charts after the bell, never a finished session.
                saved = previous.bars.get(ticker)
                if not live and saved and saved[-1].date == closing - INTERVAL:
                    data.bars[ticker] = saved
                    if ticker in previous.previous_closes:
                        data.previous_closes[ticker] = previous.previous_closes[ticker]
                    if publish:
                        publish(data, ticker)
                    continue
                loader = _yahoo_bars if ticker in VOLATILITY else prices
                pending[pool.submit(loader, ticker, opening, until)] = ticker
            if live:
                pending[pool.submit(sectors, opening, now)] = "sectors"
            for task in as_completed(pending):
                ticker = pending[task]
                try:
                    if ticker == "sectors":
                        data.sectors, data.sector_as_of = task.result()
                        if publish and data.sectors:
                            publish(data, ticker)
                        continue
                    bars, prior = task.result()
                except _AccessError as exc:
                    data.warning = str(exc)
                    continue
                # A lagging provider must not roll the chart back a bar.
                saved = previous.bars.get(ticker) if previous.session == data.session else None
                if saved and (not bars or bars[-1].date < saved[-1].date):
                    bars = saved
                    prior = previous.previous_closes.get(ticker)
                if prior is not None:
                    data.previous_closes[ticker] = prior
                data.bars[ticker] = bars
                if publish and bars:
                    publish(data, ticker)

        if not data.warning and until >= opening + INTERVAL and any(
            not data.bars[t] or data.bars[t][-1].date <= until - 2 * INTERVAL for t in FUNDS
        ):
            data.warning = f"{source} candles may be delayed or unavailable."
        elif not data.warning and live and not data.sectors:
            data.warning = "Intraday sector prices unavailable."
        self._snapshot = data
        self._slot = slot
        if cache and _shareable(data, opening, until, live):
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
