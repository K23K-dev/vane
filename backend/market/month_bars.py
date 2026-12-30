"""Finer candles for the one-month view. Daily history remains authoritative."""

from datetime import UTC, date, datetime, timedelta
from threading import Lock

import httpx
from pydantic import BaseModel

from backend.feed_http import market_client
from backend.market.bitcoin import KRAKEN, _bars
from backend.market.sessions import EASTERN, OPEN, regular_close, trading_day

_locks = {symbol: Lock() for symbol in ("spy", "qqq", "btc")}


class MonthBar(BaseModel):
    date: date
    start: str
    open: float
    high: float
    low: float
    value: float


_cache: dict[str, tuple[int, list[MonthBar]]] = {}


def _download(symbol: str, first: int, now: int):
    client = market_client.get()
    if symbol == "btc":
        data = client.get(KRAKEN, params={"pair": "XBTUSD", "interval": 240, "since": first - 1},
                          timeout=5, follow_redirects=False).raise_for_status().json()
        if data["error"]:
            raise ValueError("Kraken rejected OHLC request")
        return _bars(data["result"]["XXBTZUSD"], 4 * 3600, now)

    # Yahoo's hourly data can omit the last half hour on short sessions.
    ticker = symbol.upper()
    data = client.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
        params={"period1": first, "period2": now, "interval": "15m", "includePrePost": "false"},
        timeout=5, follow_redirects=False,
    ).raise_for_status().json()["chart"]["result"][0]
    meta = data["meta"]
    if (meta["symbol"], meta["currency"], meta["dataGranularity"]) != (ticker, "USD", "15m"):
        raise ValueError("Unexpected ETF prices")
    quote = data["indicators"]["quote"][0]
    rows = zip(data["timestamp"], quote["open"], quote["high"], quote["low"], quote["close"], strict=True)
    return _bars(rows, 900, now)


def _read(symbol: str, now: datetime) -> list[MonthBar]:
    btc = symbol == "btc"
    first = datetime.combine(now.date() - timedelta(days=38), datetime.min.time(), UTC)
    end = int(now.timestamp())
    prices = _download(symbol, int(first.timestamp()), end)
    step, size, zone = (4 * 3600, 1, UTC) if btc else (900, 4, EASTERN)
    result = []
    for offset in range(39):
        day = first.date() + timedelta(days=offset)
        if btc:
            opening = first + timedelta(days=offset)
            closing = opening + timedelta(days=1)
        elif trading_day(day):
            opening = datetime.combine(day, OPEN, EASTERN)
            closing = regular_close(day)
        else:
            continue
        # Require every start through the current bar. Ignore extra prints at the bell.
        stamps = range(int(opening.timestamp()), min(end + 1, int(closing.timestamp())), step)
        if not all(t in prices for t in stamps):
            continue
        for i in range(0, len(stamps), size):
            group = [prices[t] for t in stamps[i:i + size]]
            start = datetime.fromtimestamp(stamps[i], zone).strftime("%H:%M")
            result.append(MonthBar(date=day, start=start, open=group[0].open, high=max(p.high for p in group),
                                   low=min(p.low for p in group), value=group[-1].close))
    return result


def month_bars(symbol: str) -> list[MonthBar] | None:
    if symbol not in _locks:
        return None
    # Share one request per symbol and minute, including failures. An empty
    # response tells the chart to keep displaying its existing daily candles.
    with _locks[symbol]:
        now = datetime.now(UTC)
        minute = int(now.timestamp()) // 60
        cached = _cache.get(symbol)
        if cached and cached[0] == minute:
            return cached[1]
        try:
            bars = _read(symbol, now)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
            bars = []
        _cache[symbol] = minute, bars
        return bars
