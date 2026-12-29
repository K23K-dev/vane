"""Bounded bulk regular-session quotes for U.S. stock and ETF directories."""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime
from functools import lru_cache
from threading import Lock
from time import monotonic

from backend.cache import DiskCache
from backend.market.sessions import (
    CLOSE_GRACE, EASTERN, OPEN, latest_close_check, previous_trading_day, regular_close, trading_day,
)

log = logging.getLogger(__name__)
_CACHE = "screener-bulk-quotes-v4"
_LOCK = Lock()
_URL = "https://query2.finance.yahoo.com/v7/finance/quote"
_PRICE_FIELDS = (
    "currency,financialCurrency,regularMarketTime,regularMarketPrice,regularMarketPreviousClose,"
    "regularMarketOpen,regularMarketDayLow,regularMarketDayHigh,regularMarketVolume,"
    "firstTradeDateMilliseconds,averageDailyVolume10Day,fiftyDayAverage,twoHundredDayAverage,"
    "companyLogoUrl,logoUrl,"
)
_FIELDS = {
    "stock": _PRICE_FIELDS + "sector,industry,marketCap,sharesOutstanding,impliedSharesOutstanding,"
             "floatShares,epsTrailingTwelveMonths,trailingAnnualDividendRate,averageAnalystRating,"
             "earningsTimestamp,earningsTimestampStart,bookValue",
    "etf": _PRICE_FIELDS + "totalAssets,netAssets,netExpenseRatio,navPrice",
}
_SYMBOL = re.compile(r"[A-Z]{1,5}(?:-(?:[A-Z]|P[A-Z]|WI|WD))?")
_LOGO = re.compile(r"https://s\.yimg\.com/lb/brands/[A-Za-z0-9_-]{1,160}\.png")
_TIERS = {"NMS": "Global Select", "NGM": "Global Market", "NCM": "Capital Market"}
_STOCK_VENUES = {"NYQ": "NYSE", **dict.fromkeys(_TIERS, "NASDAQ")}
_ETF_VENUES = {**_STOCK_VENUES, "PCX": "NYSE Arca", "BTS": "Cboe BZX", "ASE": "NYSE American",
               "TEX": "TXSE", "IEX": "IEX"}
_DAILY = frozenset("S028 S029 S030 S031 S033 S036 S038 S040 S041 S042 S043 S045 S046".split())
BULK_KEYS = _DAILY | frozenset("""
    S001 S005 S006 S007 S008 S010 S017 S018 S020 S021 S024 S025 S108 S152 S162 S164 S168 S256 S257 S259
""".split())
ETF_BULK_KEYS = _DAILY | frozenset("E007 E013 E015 E107 E109 E113".split())


def _number(value: object) -> float | None:
    if type(value) in (int, float) and (value == 0 or 1e-12 <= abs(value) < 1e18):
        return float(value)
    return None


def _positive(value: object) -> float | None:
    n = _number(value)
    return n if n is not None and n > 0 else None


def _stamp(raw: object) -> datetime | None:
    seconds = _positive(raw)
    if seconds and seconds < 4_102_444_800:
        return datetime.fromtimestamp(seconds, EASTERN)
    return None


@lru_cache(maxsize=8)
def _history_starts(day: date) -> dict[int, date]:
    starts = {}
    for count in range(1, 201):
        day = previous_trading_day(day)
        if count in (10, 50, 200):
            starts[count] = day
    return starts


def _equity(q: dict, row: dict, day: date, regular: float | None) -> None:
    metrics, price, code = row["metrics"], row["price"], q["exchange"]
    metrics.update(S005=row["exchange"], S020="USD", S021="Equity")
    if code in _TIERS:
        metrics["S006"] = _TIERS[code]
    for field, key in (("sector", "S018"), ("industry", "S010")):
        label = q.get(field)
        if isinstance(label, str) and label.strip() and label.strip() not in ("N/A", "-"):
            metrics[key] = label.strip()
            if field == "sector":
                row[field] = label.strip()
    # A preferred quote can carry the common stock's earnings and share count.
    if "-P" in q["symbol"] or q["symbol"].endswith(("-WI", "-WD")):
        return
    for field, key in (("earningsTimestamp", "S017"), ("earningsTimestampStart", "S025")):
        stamp = _stamp(q.get(field))
        if stamp and (stamp.date() < day if key == "S017" else stamp.date() > day):
            metrics[key] = stamp.date().isoformat()
    rating = q.get("averageAnalystRating")
    if isinstance(rating, str) and (match := re.fullmatch(r"([1-5](?:\.\d+)?) - .+", rating)):
        score = float(match[1])
        if score <= 5:
            metrics["S001"] = score
    shares = _positive(q.get("sharesOutstanding"))
    floating = _positive(q.get("floatShares"))
    implied = _positive(q.get("impliedSharesOutstanding"))
    single_class = "-" not in q["symbol"] and not (implied and shares and implied > shares * 1.05)
    if shares:
        metrics["S024"] = shares
    if floating and single_class and (not shares or floating <= shares):
        metrics["S008"] = floating
        if shares:
            metrics["S007"] = 100 * floating / shares
    cap = _positive(q.get("marketCap"))
    if cap and regular:
        metrics["S162"] = cap * price / regular if regular != price else cap

    if q.get("financialCurrency") == "USD":
        eps = _number(q.get("epsTrailingTwelveMonths"))
        dividend = _number(q.get("trailingAnnualDividendRate"))
        book = _positive(q.get("bookValue"))
        if book and single_class:
            metrics["S164"] = price / book
        if eps is not None:
            metrics.update(S108=eps, S152=100 * eps / price)
            if eps > 0:
                row["pe"] = metrics["S168"] = price / eps
        if dividend is not None and dividend >= 0:
            metrics.update(S257=dividend, S259=100 * dividend / price)
            if eps and eps > 0:
                metrics["S256"] = 100 * dividend / eps


def _etf(q: dict, row: dict) -> None:
    metrics = row["metrics"]
    metrics.update(E007=row["exchange"], E013=1, E015="USD")
    assets = _positive(q.get("totalAssets")) or _positive(q.get("netAssets"))
    expense = _number(q.get("netExpenseRatio"))
    nav = _positive(q.get("navPrice"))
    if assets:
        metrics["E107"] = assets
    if expense is not None and 0 <= expense <= 100:
        metrics["E109"] = expense
    if nav:
        metrics["E113"] = nav


def _quote(q: dict, day: date, now: datetime, asset: str = "stock") -> dict | None:
    code = q.get("exchange")
    etf = asset == "etf"
    venues = _ETF_VENUES if etf else _STOCK_VENUES
    if (q.get("quoteType") != ("ETF" if etf else "EQUITY") or q.get("market") != "us_market"
            or q.get("currency") != "USD" or not isinstance(code, str) or code not in venues):
        return None
    observed = _stamp(q.get("regularMarketTime"))
    if (not observed or observed > now or observed.time() < OPEN
            or observed > regular_close(observed.date()) + CLOSE_GRACE):
        return None
    # During the current session Yahoo has already rolled the regular price
    # forward. Only use its previous close, never today's partial bar.
    rolled = observed.date() != day
    if rolled and (observed.date() <= day or observed.date() != now.date() or not trading_day(now.date())):
        return None
    regular = _positive(q.get("regularMarketPrice"))
    prior = _positive(q.get("regularMarketPreviousClose"))
    price = prior if rolled else regular
    if not price:
        return None
    metrics = {"S038": price}
    row = {"price": price, "exchange": venues[code], "metrics": metrics}
    for key in ("companyLogoUrl", "logoUrl"):
        logo = q.get(key)
        if isinstance(logo, str) and _LOGO.fullmatch(logo):
            row["logo"] = logo
            break
    if etf:
        _etf(q, row)
    else:
        _equity(q, row, day, regular)
    if rolled:
        row["previous_close"] = True
        return row
    previous = {}
    if prior:
        previous["S038"] = prior
        metrics.update(S041=100 * (price / prior - 1), S042=price - prior)
    opening = _positive(q.get("regularMarketOpen"))
    high = _positive(q.get("regularMarketDayHigh"))
    low = _positive(q.get("regularMarketDayLow"))
    if high and low and low <= price <= high:
        metrics.update(S031=high, S033=low)
        if prior:
            metrics["S045"] = 100 * max(high - low, abs(high - prior), abs(low - prior)) / low
        if opening and low <= opening <= high:
            metrics.update(S036=opening, S028=100 * (price / opening - 1), S029=price - opening)
            if prior:
                metrics["S030"] = 100 * (opening / prior - 1)
    volume = _number(q.get("regularMarketVolume"))
    if volume is not None and volume.is_integer() and volume >= 0:
        metrics.update(S046=volume, S040=price * volume)

    # These quote averages lag the current session by one bar. They are
    # previous values for comparisons, not the current moving averages.
    first = _stamp((_positive(q.get("firstTradeDateMilliseconds")) or 0) / 1000)
    if first:
        for n, key, field in ((10, "S026", "averageDailyVolume10Day"),
                              (50, "S097.50", "fiftyDayAverage"),
                              (200, "S097.200", "twoHundredDayAverage")):
            value = _positive(q.get(field))
            if value and first.date() <= _history_starts(day)[n]:
                previous[key] = value
    if "S046" in metrics and "S026" in previous:
        metrics["S043"] = metrics["S046"] / previous["S026"]
    if previous:
        row["previous"] = previous
    return row


def _symbols(symbols: list[str]) -> list[str]:
    aliases = {}
    ambiguous = set()
    for raw in symbols:
        if not isinstance(raw, str):
            continue
        symbol = raw.replace(".", "-")
        if _SYMBOL.fullmatch(symbol):
            if aliases.setdefault(symbol, raw) != raw:
                ambiguous.add(symbol)
    return sorted(set(aliases) - ambiguous)


def _batches(names: list[str]):
    # Leave room for the encoded field list and yfinance session parameters.
    group = []
    length = 0
    for symbol in names:
        size = len(symbol) + 3  # %2C
        if length + size > 6400 or len(group) == 900:
            yield group
            group = []
            length = 0
        group.append(symbol)
        length += size
    if group:
        yield group


def _load(names: list[str], deadline: float, asset: str) -> list:
    from backend.yahoo_client import YfData

    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    data = YfData().get_raw_json(
        _URL, params={"symbols": ",".join(names), "fields": _FIELDS[asset], "formatted": "false",
                      "region": "US", "lang": "en-US"}, timeout=min(4, remaining),
    )["quoteResponse"]
    if data.get("error") or not isinstance(data.get("result"), list) or not data["result"]:
        raise ValueError("No bulk quotes")
    return data["result"]


def _parse(rows: list, names: list[str], day: date, now: datetime, asset: str = "stock") -> dict:
    wanted = set(names)
    seen = set()
    quotes = {}
    for q in rows:
        symbol = q.get("symbol") if isinstance(q, dict) else None
        if not isinstance(symbol, str) or symbol not in wanted:
            continue
        if symbol in seen:
            quotes.pop(symbol, None)
            continue
        seen.add(symbol)
        item = _quote(q, day, now, asset)
        if item:
            quotes[symbol] = item
    return quotes


def _fetch(names: list[str], day: date, now: datetime, asset: str) -> tuple[dict, int]:
    deadline = monotonic() + 10
    quotes = {}
    failed = 0
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        jobs = {pool.submit(_load, group, deadline, asset): group for group in _batches(names)}
        done, pending = wait(jobs, timeout=max(0, deadline - monotonic()))
        failed += len(pending)
        for job in done:
            try:
                quotes.update(_parse(job.result(), jobs[job], day, now, asset))
            except Exception as exc:
                failed += 1
                log.debug("Bulk quote page failed (%s)", type(exc).__name__)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return quotes, failed


def _cached(saved: object, day: date, names: list[str]) -> bool:
    try:
        quotes = saved["quotes"]
        return (isinstance(quotes, dict) and bool(quotes) and quotes.keys() <= set(names)
                and date.fromisoformat(saved["as_of"]) <= day and isinstance(saved["warnings"], list)
                and all(isinstance(row, dict) and _positive(row.get("price"))
                        and isinstance(row.get("metrics"), dict)
                        and ("logo" not in row or _LOGO.fullmatch(row["logo"])) for row in quotes.values()))
    except (TypeError, ValueError, KeyError):
        return False


def get_quotes(cache: DiskCache, now: datetime, refresh: bool = False, *,
               symbols: list[str], asset: str = "stock") -> dict:
    """Only return observations for a single session. Keep prior cached dates explicit."""
    now = now.astimezone(EASTERN)
    day = latest_close_check(now).date()
    names = _symbols(symbols)
    if not names or len(names) > 12_000:
        raise ValueError("Expected a bounded list of US market symbols")
    if asset not in _FIELDS:
        raise ValueError("Unknown bulk quote asset type")
    key = asset + ":" + ",".join(names)
    with _LOCK:
        saved = cache.get_json(_CACHE, key, max_age_seconds=7 * 86400)
        if not _cached(saved, day, names):
            saved = None
        current = bool(saved and saved["as_of"] == day.isoformat())
        if current and not refresh and (not saved["warnings"] or cache.get_bytes(_CACHE, key, max_age_seconds=300)):
            return saved

        quotes, failures = _fetch(names, day, now, asset)
        # Keep the best available full bars on same-session refresh. Never mix
        # cached rows from an earlier day with a new exchange session.
        warnings = []
        stale = False
        if saved and (not quotes or (current and failures and len(quotes) < len(saved["quotes"]))):
            return {**saved, "stale": True,
                    "warnings": [*saved["warnings"], "Quote refresh incomplete. Showing the cached snapshot."]}
        if current:
            for symbol, row in saved["quotes"].items():
                if symbol in quotes and quotes[symbol].get("previous_close") and not row.get("previous_close"):
                    quotes[symbol] = row
        if not quotes:
            warnings.append("Market prices unavailable. Refresh to retry.")
            stale = True
        elif failures:
            warnings.append("Some bulk quote requests failed. Refresh to retry missing prices.")
        if any(q.get("previous_close") for q in quotes.values()):
            warnings.append("During trading, some prices use Yahoo’s previous close. Session change, volume "
                            "and daily ranges are unavailable for those listings.")
        result = {"quotes": quotes, "as_of": day.isoformat() if quotes else None,
                  "retrieved": now.isoformat(timespec="seconds"), "stale": stale, "warnings": warnings}
        if quotes:
            try:
                cache.put_json(_CACHE, key, result)
            except OSError:
                warnings.append("Quote cache could not be updated.")
        return result
