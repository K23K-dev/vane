"""On-demand prices for the latest regular U.S. trading session."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from math import isfinite
from threading import Lock
from time import monotonic

import httpx
from dateutil.easter import easter
from pydantic import BaseModel, Field

from backend.feed_http import market_client
from backend.market.indicators import EASTERN, SECTORS
from backend.options.chain import regular_close

INTERVAL = timedelta(minutes=5)
DAY = timedelta(days=1)
FUNDS = ("spy", "qqq")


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


def _bars(key: str, ticker: str, opening: datetime, until: datetime) -> list[Bar]:
    day = opening.date().isoformat()
    rows = _get(key, f"tiingo/equity/intraday/{ticker}/prices", startDate=day, endDate=day,
                resampleFreq="5min", afterHours="false", forceFill="false")
    prices = ((_time(r.get("date")), r.get("open"), r.get("high"), r.get("low"), r.get("close")) for r in rows)
    return _completed_bars(prices, opening, until)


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


def _yahoo_bars(ticker: str, opening: datetime, until: datetime) -> list[Bar]:
    try:
        symbol = ticker.upper()
        data = _yahoo(f"v8/finance/chart/{symbol}")["chart"]["result"][0]
        meta = data["meta"]
        if meta["symbol"] != symbol or meta["currency"] != "USD" or meta["dataGranularity"] != "5m":
            return []
        # The final quote may be a single trade or a still-forming bar.
        # Don't accept a partial interval even when the provider is delayed.
        last = _epoch(meta["regularMarketTime"])
        if not last or last < opening:
            return []
        quote = data["indicators"]["quote"][0]
        prices = zip(map(_epoch, data["timestamp"]), quote["open"], quote["high"],
                     quote["low"], quote["close"], strict=True)
        return _completed_bars(prices, opening, min(until, last + timedelta(seconds=1)))
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return []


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


class _Feed:
    """One shared refresh per process, including failures and manual reloads."""

    def __init__(self):
        self._lock = Lock()
        self._snapshot = Intraday()
        self._slot: datetime | None = None

    def _refresh(self, now: datetime | None, prices, sectors, source: str) -> Intraday:
        now = now or datetime.now(UTC)
        opening, closing = _session(now)
        live = now < closing
        previous = self._snapshot
        # Align to exchange bars, not request times. A second tab may poll
        # a fraction of a second earlier than the first tab in the next slot.
        slot = now - (now - opening) % INTERVAL
        if self._slot == slot or (not live and self._slot == closing and not previous.warning):
            return previous

        previous_open, _ = _session(opening - INTERVAL)
        data = Intraday(configured=True, source=source, session=opening.date(), previous_session=previous_open.date())
        until = min(closing, now)
        with ThreadPoolExecutor(max_workers=3) as pool:
            charts = {t: pool.submit(prices, t, opening, until) for t in FUNDS}
            quotes = pool.submit(sectors, opening, now) if live else None
            for ticker, chart in charts.items():
                try:
                    bars = chart.result()
                except _AccessError as exc:
                    data.warning = str(exc)
                    continue
                # A lagging provider must not roll the chart back a bar.
                if previous.session == data.session and previous.bars[ticker]:
                    saved = previous.bars[ticker]
                    if not bars or bars[-1].date < saved[-1].date:
                        bars = saved
                data.bars[ticker] = bars
            if quotes:
                try:
                    data.sectors, data.sector_as_of = quotes.result()
                except _AccessError as exc:
                    data.warning = str(exc)

        if not data.warning and until >= opening + INTERVAL and any(
            not bars or bars[-1].date <= until - 2 * INTERVAL for bars in data.bars.values()
        ):
            data.warning = f"{source} candles may be delayed or unavailable."
        elif not data.warning and live and not data.sectors:
            data.warning = "Intraday sector prices unavailable."
        self._snapshot = data
        self._slot = closing if not live and not data.warning else slot
        return data


class TiingoFeed(_Feed):
    def __init__(self):
        super().__init__()
        self._credential: int | None = None

    def read(self, key: str, now: datetime | None = None) -> Intraday:
        with self._lock:
            # Keep only a process-local change detector, never the API key.
            if self._credential != hash(key):
                self._credential = hash(key)
                self._snapshot = Intraday()
                self._slot = None
            if not key:
                return self._snapshot
            return self._refresh(now, partial(_bars, key), partial(_sectors, key), "Tiingo")


class YahooFeed(_Feed):
    def read(self, now: datetime | None = None) -> Intraday:
        with self._lock:
            return self._refresh(now, _yahoo_bars, _yahoo_sectors, "Yahoo Finance")
