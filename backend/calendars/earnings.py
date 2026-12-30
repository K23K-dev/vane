"""Upcoming earnings from EarningsNxt's public, keyless calendar API."""

from __future__ import annotations

import logging
import math
import re
import sqlite3
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError

from backend import USER_AGENT
from backend.cache import DiskCache
from backend.health import observe
from backend.market.sessions import EASTERN, OPEN, regular_close
from backend.settings import Settings

log = logging.getLogger(__name__)
BASE = "https://earningsnxt.ai"
ENDPOINT = f"{BASE}/api/v1/calendar"
PAGE_LIMIT = 500
QUOTE_BATCH_SIZE = 100
CACHE_KEY = "earningsnxt-yahoo-30-days-v3"
MAX_CACHE_AGE = timedelta(days=7)
RETRY_DELAY = timedelta(minutes=5)
SP500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NASDAQ100 = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
MAX_EPS_LOOKUPS = 48
LISTING_EXCHANGES = {
    "NYQ": "NYSE", "NYSE": "NYSE",
    "NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ",
    "NasdaqGS": "NASDAQ", "NasdaqGM": "NASDAQ", "NasdaqCM": "NASDAQ",
    "ASE": "AMEX", "NYSE American": "AMEX",
    "BTS": "CBOE", "Cboe US": "CBOE",
}
router = APIRouter()


class EarningsEvent(BaseModel):
    date: date
    symbol: str
    company: str
    exchange: str | None = None
    session: Literal["Before open", "After close"] | None = None
    status: Literal["Confirmed", "Estimated"] | None = None
    source_url: str
    market_cap: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    is_sp500: bool | None = None
    is_nasdaq100: bool | None = None
    expected_eps: float | None = Field(default=None, allow_inf_nan=False)
    implied_move_pct: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class EarningsCalendar(BaseModel):
    source: str = "EarningsNxt / Yahoo Finance"
    fetched_at: datetime
    end_date: date
    refreshing: bool = False
    # Request-local health metadata. Saved snapshots and API clients keep the same schema.
    fallback: Literal["missing", "saved"] | None = Field(default=None, exclude=True)
    events: list[EarningsEvent] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def visible(self, now: datetime, *, refreshing: bool = False) -> EarningsCalendar:
        local = now.astimezone(EASTERN)
        today = local.date()
        opened = local.time() >= OPEN
        events = [event for event in self.events if event.date >= today
                  and not (opened and event.date == today and event.session == "Before open")]
        return self.model_copy(update={"events": events, "refreshing": refreshing})


def _number(value: object) -> float | None:
    if not isinstance(value, (float, int)) or isinstance(value, bool):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _events(data: dict, start: date, end: date) -> list[EarningsEvent]:
    rows = data.get("events")
    if (data.get("from") != start.isoformat() or data.get("to") != end.isoformat()
            or not isinstance(rows, list) or data.get("count") != len(rows)):
        raise ValueError("Invalid earnings calendar response")
    events = []
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Invalid earnings calendar row")
        if row.get("status") in {"reported", "completed", "cancelled", "canceled"}:
            continue
        symbol, company = row.get("symbol"), row.get("company")
        if (not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,15}", symbol)
                or not isinstance(company, str) or not company.strip()):
            raise ValueError("Missing earnings issuer")
        day = date.fromisoformat(row["reportDate"])
        if not start <= day <= end:
            continue
        url = row.get("webUrl") or ""
        parsed = urlsplit(url) if isinstance(url, str) else None
        if (not parsed or parsed.scheme != "https" or parsed.netloc != "earningsnxt.ai"
                or not parsed.path.startswith(f"/ticker/{symbol}/earnings/")):
            url = f"{BASE}/ticker/{symbol}"
        estimates = row.get("estimates")
        move = _number(row.get("impliedMovePct"))
        events.append(EarningsEvent(
            date=day, symbol=symbol, company=company.strip(), source_url=url,
            session={"BMO": "Before open", "AMC": "After close"}.get(row.get("reportTime")),
            status="Estimated",
            expected_eps=_number(estimates.get("consensusEps")) if isinstance(estimates, dict) else None,
            # EarningsNxt supplies percentage points, e.g. 5.9 means a ±5.9% move.
            implied_move_pct=move if move is not None and move >= 0 else None,
        ))
    return events


def _download(client: httpx.Client, start: date, end: date) -> tuple[list[EarningsEvent], bool]:
    response = client.get(ENDPOINT, params={"from": start.isoformat(), "to": end.isoformat(), "limit": PAGE_LIMIT})
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise TypeError("Invalid earnings calendar envelope")
    events = _events(data, start, end)
    return events, data["count"] >= PAGE_LIMIT


def _yahoo_results(path: str, section: str, *, timeout: float, **params: str) -> list:
    """Optional metadata must never prevent the calendar from loading."""
    from backend.yahoo_client import YfData

    try:
        data = YfData().get_raw_json(
            f"https://query1.finance.yahoo.com/{path}",
            params={**params, "formatted": "false"}, timeout=timeout,
        )
    except Exception as exc:
        log.debug("Yahoo %s request failed (%s)", section, type(exc).__name__)
        return []
    payload = data.get(section) if isinstance(data, dict) else None
    rows = payload.get("result") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


def _yahoo_symbol(symbol: str) -> str:
    # Keep the source's spelling for display and EarningsNxt links.
    return symbol.replace(".", "-")


def _quotes(symbols: list[str]) -> dict[str, dict]:
    rows = _yahoo_results("v7/finance/quote", "quoteResponse", symbols=",".join(symbols), timeout=3)
    requested = set(symbols)
    return {
        row["symbol"]: row for row in rows
        if isinstance(row, dict) and isinstance(row.get("symbol"), str) and row["symbol"] in requested
    }


def _eastern_stamp(value: object) -> datetime | None:
    stamp = _number(value)
    if stamp is None or stamp <= 0:
        return None
    try:
        return datetime.fromtimestamp(stamp, EASTERN)
    except (ValueError, OverflowError, OSError):
        return None


def _fetch_quotes(symbols: list[str]) -> tuple[dict[str, dict], bool]:
    if len(symbols) <= QUOTE_BATCH_SIZE:
        quotes = _quotes(symbols)
    else:
        batches = [symbols[i:i + QUOTE_BATCH_SIZE] for i in range(0, len(symbols), QUOTE_BATCH_SIZE)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            quotes = {sym: q for batch in pool.map(_quotes, batches) for sym, q in batch.items()}
    return quotes, any(symbol not in quotes for symbol in symbols)


def listing_exchange(quote: dict) -> str | None:
    for name in (quote.get("exchange"), quote.get("fullExchangeName")):
        if isinstance(name, str) and name in LISTING_EXCHANGES:
            return LISTING_EXCHANGES[name]
    return None


def _verify(events: list[EarningsEvent], start: date, end: date) -> tuple[list[EarningsEvent], bool]:
    if not events:
        return [], False
    quotes, incomplete = _fetch_quotes(sorted({_yahoo_symbol(event.symbol) for event in events}))
    checked = []
    for event in events:
        symbol = _yahoo_symbol(event.symbol)
        quote = quotes.get(symbol, {})
        if quote and (quote.get("market") != "us_market" or quote.get("quoteType") != "EQUITY"):
            continue
        cap = _number(quote.get("marketCap")) if quote.get("currency") == "USD" else None
        event = event.model_copy(update={
            "exchange": listing_exchange(quote), "market_cap": cap if cap is not None and cap > 0 else None,
        })
        first = _eastern_stamp(quote.get("earningsTimestampStart"))
        last = _eastern_stamp(quote.get("earningsTimestampEnd"))
        estimate = quote.get("isEarningsDateEstimate")
        if first is None or last is None or not isinstance(estimate, bool) or last < first:
            checked.append(event)
            continue
        # The last actual report and the next expected range are separate Yahoo fields.
        # Never assign a date to the beginning of a multi-day estimated window.
        if first.date() != last.date():
            if first.date() <= event.date <= last.date():
                checked.append(event)
            continue
        day = first.date()
        if not start <= day <= end:
            continue
        if event.date != day:
            # A correction may cross an options expiry or even a fiscal quarter.
            event.date = day
            event.session = event.implied_move_pct = event.expected_eps = None
        actual = _eastern_stamp(quote.get("earningsTimestamp"))
        if not estimate and actual is not None and actual.date() == day:
            event.status = "Confirmed"
            # A confirmed time can contradict the estimate even on the same date.
            event.session = None
            if time(4) <= actual.time() < OPEN:
                event.session = "Before open"
            elif regular_close(day) <= actual and actual.time() < time(22):
                event.session = "After close"
        else:
            event.status = "Estimated"
        event.source_url = f"https://finance.yahoo.com/quote/{symbol}/"
        checked.append(event)
    return checked, incomplete


def _constituents(client: httpx.Client, url: str, count: int) -> set[str] | None:
    """Unusable or incomplete tables mean unknown membership, never an empty index."""
    from bs4 import BeautifulSoup, SoupStrainer

    try:
        response = client.get(url, headers={
            "User-Agent": f"{USER_AGENT} (https://github.com/K23K-dev/vane)",
            "Accept": "text/html",
        }, timeout=3)
        response.raise_for_status()
        table = BeautifulSoup(response.content, "html.parser", parse_only=SoupStrainer("table", id="constituents"))
        header = table.find("th")
        if not header or header.get_text(strip=True) not in {"Ticker", "Symbol"}:
            return None
        symbols = set()
        for row in table.find_all("tr"):
            cell = row.find("td")
            if cell is None:
                continue
            symbol = cell.get_text(strip=True).replace(".", "-")
            if not re.fullmatch(r"[A-Z0-9-]{1,16}", symbol):
                return None
            symbols.add(symbol)
        # Multiple share classes account for the extra securities in these lists.
        return symbols if count <= len(symbols) <= count + 10 else None
    except (httpx.HTTPError, ValueError, OSError):
        return None


def _expected_eps(event: EarningsEvent, deadline: float) -> float | None:
    """Only the upcoming report's EPS consensus, never trailing or annual EPS."""
    remaining = deadline - monotonic()
    if remaining < 0.2:
        return None
    rows = _yahoo_results(
        f"v10/finance/quoteSummary/{_yahoo_symbol(event.symbol)}", "quoteSummary",
        modules="calendarEvents", timeout=min(2, remaining),
    )
    try:
        earnings = rows[0]["calendarEvents"]["earnings"]
        dates = earnings["earningsDate"]
    except (IndexError, KeyError, TypeError):
        return None
    if not isinstance(dates, list) or len(dates) != 1:
        return None
    report = _eastern_stamp(dates[0])
    if report is None or report.date() != event.date:
        return None
    return _number(earnings.get("earningsAverage"))


def _enrich(client: httpx.Client, events: list[EarningsEvent]) -> None:
    if not events:
        return
    # Limit optional requests on busy earnings weeks. Favor the nearest reports,
    # then the largest issuers. One calendar refresh serves all viewers for the day.
    missing = sorted((e for e in events if e.expected_eps is None and e.market_cap is not None),
                     key=lambda e: (e.date, -(e.market_cap or 0)))
    deadline = monotonic() + 4
    with ThreadPoolExecutor(max_workers=6) as pool:
        sp = pool.submit(_constituents, client, SP500, 500)
        ndx = pool.submit(_constituents, client, NASDAQ100, 100)
        pending = [(e, pool.submit(_expected_eps, e, deadline)) for e in missing[:MAX_EPS_LOOKUPS]]
        sp_symbols, ndx_symbols = sp.result(), ndx.result()
        for event in events:
            symbol = _yahoo_symbol(event.symbol)
            event.is_sp500 = symbol in sp_symbols if sp_symbols is not None else None
            event.is_nasdaq100 = symbol in ndx_symbols if ndx_symbols is not None else None
        for event, future in pending:
            event.expected_eps = future.result()


class EarningsService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self.lock = Lock()
        self.retry_after: datetime | None = None
        self.last_failure = ""
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="earnings-refresh")
        self._pending: Future[EarningsCalendar] | None = None

    def _cached(self, now: datetime) -> EarningsCalendar | None:
        body = self.cache.get_json("earnings-calendar", CACHE_KEY, max_age_seconds=MAX_CACHE_AGE.total_seconds())
        if body is None:
            return None
        try:
            saved = EarningsCalendar.model_validate(body)
            if saved.fetched_at.tzinfo and timedelta() <= now - saved.fetched_at < MAX_CACHE_AGE:
                return saved
        except ValidationError:
            pass
        return None

    def _fallback(self, saved: EarningsCalendar | None, now: datetime, message: str) -> EarningsCalendar:
        if saved is None:
            end = now.astimezone(EASTERN).date() + timedelta(days=29)
            return EarningsCalendar(fetched_at=now, end_date=end, warnings=[message], fallback="missing")
        stamp = saved.fetched_at.astimezone(EASTERN)
        return saved.model_copy(update={"fallback": "saved", "warnings": [
            f"{message} Showing the calendar saved on {stamp:%b %d}.", *saved.warnings,
        ]})

    def _failed(self, saved: EarningsCalendar | None, now: datetime, message: str) -> EarningsCalendar:
        with self.lock:
            self.retry_after = now + RETRY_DELAY
            self.last_failure = message
        return self._fallback(saved, now, message)

    @staticmethod
    def _fresh(saved: EarningsCalendar | None, now: datetime) -> bool:
        if not saved or saved.fetched_at.astimezone(EASTERN).date() != now.astimezone(EASTERN).date():
            return False
        partial = any("could not verify" in message for message in saved.warnings)
        return not partial or now - saved.fetched_at < RETRY_DELAY

    def _refresh(self, client: httpx.Client | None, now: datetime, saved: EarningsCalendar | None) -> EarningsCalendar:
        # Windows Task Scheduler and the web server use separate processes. SQLite's
        # exclusive writer lease is released by the OS if the holder exits.
        started = monotonic()
        lease = self.cache.root / "earnings-calendar" / "refresh.sqlite3"
        try:
            lease.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(lease, timeout=30)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                current = now + timedelta(seconds=monotonic() - started)
                updated = self._cached(current)
                if self._fresh(updated, current):
                    return updated
                return self._fetch(client, now, saved)
        except (OSError, sqlite3.Error):
            return self._failed(saved, now, "The earnings refresh is temporarily unavailable.")

    def _fetch(self, client: httpx.Client | None, now: datetime, saved: EarningsCalendar | None) -> EarningsCalendar:
        today = now.astimezone(EASTERN).date()
        end = today + timedelta(days=29)
        try:
            # Certificate loading dominates HTTPX setup on Windows. Only a refresh needs a client.
            with (nullcontext(client) if client is not None else httpx.Client(
                timeout=3.5, headers={"User-Agent": f"{USER_AGENT} earnings calendar", "Accept": "application/json"},
            )) as http:
                events, capped = _download(http, today, end)
                if capped:
                    middle = today + (end - today) // 2
                    first, first_capped = _download(http, today, middle)
                    second, second_capped = _download(http, middle + timedelta(days=1), end)
                    events, capped = first + second, first_capped or second_capped
                events, unverified = _verify(events, today, end)
                if unverified and saved:
                    return self._failed(saved, now, "Yahoo Finance could not verify report dates.")
                events = list({(e.date, e.symbol): e for e in events}.values())
                _enrich(http, events)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, OSError):
            return self._failed(saved, now, "The earnings calendar is temporarily unavailable.")

        warnings = []
        if unverified:
            warnings.append("Yahoo Finance could not verify some report dates. Those dates are estimates.")
        if capped:
            warnings.append("EarningsNxt reached its calendar limit. Some reports may be missing.")
        sessions = {"Before open": 0, "After close": 1, None: 2}
        events.sort(key=lambda e: (e.date, sessions[e.session], e.symbol))
        schedule = EarningsCalendar(fetched_at=now, end_date=end, events=events, warnings=warnings)
        self.cache.put_json("earnings-calendar", CACHE_KEY, schedule.model_dump(mode="json", exclude={"refreshing"}))
        with self.lock:
            self.retry_after = None
            self.last_failure = ""
        return schedule

    def upcoming(self, client: httpx.Client | None, now: datetime, *, wait: bool = True) -> EarningsCalendar:
        today = now.astimezone(EASTERN).date()
        with self.lock:
            saved = self._cached(now)
            if self._fresh(saved, now):
                return saved.visible(now)
            if saved and saved.end_date < today:
                saved = None
            if self._pending is None or self._pending.done():
                if self.retry_after and now < self.retry_after:
                    return self._fallback(saved, now, self.last_failure).visible(now)
                self._pending = self._pool.submit(self._refresh, client, now, saved)
            pending = self._pending
            if saved and not wait:
                return saved.visible(now, refreshing=True)
        return pending.result().visible(now)


@lru_cache(maxsize=1)
def earnings_service() -> EarningsService:
    return EarningsService(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/earnings")
def earnings_calendar(wait: bool = False) -> EarningsCalendar:
    schedule = earnings_service().upcoming(None, datetime.now(UTC), wait=wait)
    observe("earnings", None if schedule.fallback == "missing" else schedule.fetched_at,
            fallback=schedule.refreshing or schedule.fallback == "saved")
    return schedule
