"""Upcoming earnings from EarningsNxt's public, keyless calendar API."""

from __future__ import annotations

import re
import sqlite3
from time import monotonic
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError
from yfinance.data import YfData

from quantdesk.cache import DiskCache
from quantdesk.calendar_api import EASTERN
from quantdesk.settings import Settings


BASE = "https://earningsnxt.ai"
ENDPOINT = f"{BASE}/api/v1/calendar"
PAGE_LIMIT = 500
PREVIOUS_CACHE_KEY = "earningsnxt-yahoo-30-days-v1"
CACHE_KEY = "earningsnxt-yahoo-30-days-v2"
LISTING_EXCHANGES = {
    "NYQ": "NYSE", "NYSE": "NYSE",
    "NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ",
    "NasdaqGS": "NASDAQ", "NasdaqGM": "NASDAQ", "NasdaqCM": "NASDAQ",
    "ASE": "AMEX", "NYSE American": "AMEX",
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


class EarningsCalendar(BaseModel):
    source: str = "EarningsNxt / Yahoo Finance"
    fetched_at: datetime
    end_date: date
    refreshing: bool = False
    events: list[EarningsEvent] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _events(data: dict, start: date, end: date) -> list[EarningsEvent]:
    rows = data.get("events")
    if (data.get("from") != start.isoformat() or data.get("to") != end.isoformat()
            or not isinstance(rows, list) or data.get("count") != len(rows)):
        raise ValueError("Invalid earnings calendar response")
    events = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid earnings calendar row")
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
        events.append(EarningsEvent(
            date=day, symbol=symbol, company=company.strip(), source_url=url,
            session={"BMO": "Before open", "AMC": "After close"}.get(row.get("reportTime")),
            status="Estimated",
        ))
    return events


def _download(client: httpx.Client, start: date, end: date) -> tuple[list[EarningsEvent], bool]:
    response = client.get(ENDPOINT, params={"from": start.isoformat(), "to": end.isoformat(), "limit": PAGE_LIMIT})
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Invalid earnings calendar envelope")
    events = _events(data, start, end)
    return events, data["count"] >= PAGE_LIMIT


def _quotes(symbols: list[str]) -> dict[str, dict]:
    # The same quote endpoint and session transport used by yfinance's Ticker.info.
    try:
        data = YfData().get_raw_json("https://query1.finance.yahoo.com/v7/finance/quote",
                                    params={"symbols": ",".join(symbols), "formatted": "false"}, timeout=3)
        return {q["symbol"]: q for q in data["quoteResponse"]["result"]
                if isinstance(q, dict) and q.get("symbol") in symbols}
    except Exception:
        return {}


def _eastern_stamp(value: object) -> datetime | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, EASTERN)
    except (ValueError, OverflowError, OSError):
        return None


def _verify(events: list[EarningsEvent], start: date, end: date) -> tuple[list[EarningsEvent], bool]:
    if not events:
        return [], False
    symbols = sorted({event.symbol for event in events})
    batches = [symbols[i:i + 100] for i in range(0, len(symbols), 100)]
    with ThreadPoolExecutor(max_workers=min(3, len(batches))) as pool:
        results = list(pool.map(_quotes, batches))
    incomplete = any(not batch for batch in results)
    quotes = {sym: q for batch in results for sym, q in batch.items()}
    checked = []
    for event in events:
        quote = quotes.get(event.symbol, {})
        if quote and (quote.get("market") != "us_market" or quote.get("quoteType") != "EQUITY"):
            continue
        venue = LISTING_EXCHANGES.get(quote.get("exchange")) or LISTING_EXCHANGES.get(quote.get("fullExchangeName"))
        if venue:
            event = event.model_copy(update={"exchange": venue})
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
        session = event.session if event.date == day else None
        actual = _eastern_stamp(quote.get("earningsTimestamp"))
        confirmed = estimate is False and actual is not None and actual.date() == day
        if confirmed:
            if time(4) <= actual.time() < time(9, 30):
                session = "Before open"
            elif time(16) <= actual.time() < time(22):
                session = "After close"
        checked.append(event.model_copy(update={
            "date": day, "session": session, "status": "Confirmed" if confirmed else "Estimated",
            "source_url": f"https://finance.yahoo.com/quote/{event.symbol}/",
        }))
    return checked, incomplete


def _visible(calendar: EarningsCalendar, now: datetime) -> EarningsCalendar:
    local = now.astimezone(EASTERN)
    events = [event for event in calendar.events if event.date >= local.date()
              and not (event.date == local.date() and event.session == "Before open" and local.time() >= time(9, 30))]
    return calendar.model_copy(update={"events": events})


class EarningsService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self.lock = Lock()
        self.retry_after: datetime | None = None
        self.last_failure = ""
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="earnings-refresh")
        self._pending: Future[EarningsCalendar] | None = None

    def _cached(self, now: datetime, key: str = CACHE_KEY) -> EarningsCalendar | None:
        body = self.cache.get_json("earnings-calendar", key, max_age_seconds=7 * 86400)
        if body is None:
            return None
        try:
            saved = EarningsCalendar.model_validate(body)
            if saved.fetched_at.tzinfo and timedelta() <= now - saved.fetched_at < timedelta(days=7):
                return saved
        except ValidationError:
            pass
        return None

    def _fallback(self, saved: EarningsCalendar | None, now: datetime, message: str) -> EarningsCalendar:
        if saved is None:
            end = now.astimezone(EASTERN).date() + timedelta(days=29)
            return EarningsCalendar(fetched_at=now, end_date=end, warnings=[message])
        schedule = _visible(saved, now)
        stamp = saved.fetched_at.astimezone(EASTERN)
        return schedule.model_copy(update={"warnings": [
            f"{message} Showing the calendar saved on {stamp:%b %d}.", *saved.warnings,
        ]})

    def _failed(self, saved: EarningsCalendar | None, now: datetime, message: str) -> EarningsCalendar:
        with self.lock:
            self.retry_after = now + timedelta(minutes=5)
            self.last_failure = message
        return self._fallback(saved, now, message)

    @staticmethod
    def _fresh(saved: EarningsCalendar | None, now: datetime) -> bool:
        if not saved or saved.fetched_at.astimezone(EASTERN).date() != now.astimezone(EASTERN).date():
            return False
        partial = any("could not verify" in message for message in saved.warnings)
        return not partial or now - saved.fetched_at < timedelta(minutes=5)

    def _refresh(self, client: httpx.Client | None, now: datetime, saved: EarningsCalendar | None) -> EarningsCalendar:
        # Windows Task Scheduler and the web server use separate processes. SQLite's
        # exclusive writer lease is released by the OS if the holder exits.
        started = monotonic()
        lease = self.cache.root / "earnings-calendar" / "refresh.sqlite3"
        try:
            with closing(sqlite3.connect(lease, timeout=30)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                current = now + timedelta(seconds=monotonic() - started)
                updated = self._cached(current)
                if self._fresh(updated, current):
                    return updated
                return self._fetch(client, now, saved)
        except sqlite3.Error:
            return self._failed(saved, now, "The earnings refresh is temporarily unavailable.")

    def _fetch(self, client: httpx.Client | None, now: datetime, saved: EarningsCalendar | None) -> EarningsCalendar:
        today = now.astimezone(EASTERN).date()
        end = today + timedelta(days=29)
        try:
            # Certificate loading dominates HTTPX setup on Windows. Only a refresh needs a client.
            with (nullcontext(client) if client is not None else httpx.Client(
                timeout=3.5, headers={"User-Agent": "Disclosed/0.1 earnings calendar", "Accept": "application/json"},
            )) as http:
                events, capped = _download(http, today, end)
                if capped:
                    middle = today + (end - today) // 2
                    first, first_capped = _download(http, today, middle)
                    second, second_capped = _download(http, middle + timedelta(days=1), end)
                    events, capped = first + second, first_capped or second_capped
        except (httpx.HTTPError, KeyError, ValueError, TypeError, OSError):
            return self._failed(saved, now, "The earnings calendar is temporarily unavailable.")

        events, unverified = _verify(events, today, end)
        if unverified and saved:
            return self._failed(saved, now, "Yahoo Finance could not verify report dates.")
        warnings = []
        if unverified:
            warnings.append("Yahoo Finance could not verify some report dates. Those dates are estimates.")
        if capped:
            warnings.append("EarningsNxt reached its calendar limit. Some reports may be missing.")
        by_key = {(event.date, event.symbol): event for event in events}
        sessions = {"Before open": 0, "After close": 1, None: 2}
        schedule = EarningsCalendar(
            fetched_at=now, end_date=end,
            events=sorted(by_key.values(), key=lambda e: (e.date, sessions[e.session], e.symbol)),
            warnings=warnings,
        )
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
                return _visible(saved, now)
            saved = saved or self._cached(now, PREVIOUS_CACHE_KEY)
            if saved and saved.end_date < today:
                saved = None
            if self._pending is None or self._pending.done():
                if self.retry_after and now < self.retry_after:
                    return self._fallback(saved, now, self.last_failure)
                self._pending = self._pool.submit(self._refresh, client, now, saved)
            pending = self._pending
            if saved and not wait:
                return _visible(saved, now).model_copy(update={"refreshing": True})
        return _visible(pending.result(), now)


@lru_cache(maxsize=1)
def earnings_service() -> EarningsService:
    return EarningsService(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/earnings", response_model=EarningsCalendar)
def earnings_calendar(wait: bool = False) -> EarningsCalendar:
    return earnings_service().upcoming(None, datetime.now(UTC), wait=wait)
