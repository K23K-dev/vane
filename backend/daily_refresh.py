"""Refresh the dashboard's normal disk caches without starting the web server."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from contextlib import suppress
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

from backend.cache import atomic_write
from backend.calendars.earnings import earnings_calendar
from backend.calendars.economic import EASTERN, economic_calendar
from backend.market.api import market_service
from backend.market.indicators import OPTIONAL_INDICATORS, OPTIONAL_WARNINGS
from backend.options.api import get_puts
from backend.settings import Settings

OPTION_TIMES = (time(9, 35), time(15, 55))
EVENING_TIME = time(18, 30)
log = logging.getLogger(__name__)


def latest_scheduled_run(now: datetime, hour: time = EVENING_TIME) -> datetime:
    local = now.astimezone(EASTERN)
    due = datetime.combine(local.date(), hour, EASTERN)
    if due > local:
        due -= timedelta(days=1)
    while due.weekday() >= 5:
        due -= timedelta(days=1)
    return due


def latest_options_run(now: datetime) -> datetime:
    return max(latest_scheduled_run(now, hour) for hour in OPTION_TIMES)


def next_refresh_time(now: datetime) -> datetime:
    local = now.astimezone(EASTERN)
    day = local.date()
    while True:
        if day.weekday() < 5:
            for hour in (*OPTION_TIMES, EVENING_TIME):
                upcoming = datetime.combine(day, hour, EASTERN)
                if upcoming > local:
                    return upcoming
        day += timedelta(days=1)


def _read_status(path: Path) -> dict:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_status(path: Path, status: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(status, indent=2, default=str).replace("\n", os.linesep)
    atomic_write(path, text.encode("utf-8"))


def _market() -> dict:
    snapshot = market_service().snapshot()
    dates = {s.ticker: s.as_of for s in snapshot.sectors if s.day_pct is not None}
    required = [s for s in snapshot.indicators if s.id not in OPTIONAL_INDICATORS]
    return {
        "ok": bool(dates) and len(dates) == len(snapshot.sectors)
              and bool(required) and all(s.value is not None for s in required)
              and all(w.startswith(OPTIONAL_WARNINGS) for w in snapshot.warnings),
        "indicators": sum(s.value is not None for s in snapshot.indicators),
        "sector_closes": dates,
        "warnings": snapshot.warnings,
    }


def _calendar() -> dict:
    schedule = economic_calendar()
    unavailable = any("unavailable" in warning.lower() for warning in schedule.warnings)
    return {"ok": bool(schedule.events) and not unavailable, "events": len(schedule.events), "warnings": schedule.warnings}


def _earnings() -> dict:
    schedule = earnings_calendar(wait=True)
    return {
        "ok": not schedule.warnings,
        "source": schedule.source,
        "events": len(schedule.events),
        "fetched_at": schedule.fetched_at.isoformat(),
        "through": schedule.end_date,
        "warnings": schedule.warnings,
    }


def _puts() -> dict:
    snapshot = get_puts(ticker="QQQ", refresh=True)
    quotes = sum(
        row.bid is not None and row.ask is not None and 0 < row.bid <= row.ask
        for row in snapshot.puts
    )
    ivs = sum(row.iv is not None and row.iv > 0 for row in snapshot.puts)
    usable = quotes > 0 and ivs > 0 and not snapshot.quote_fallback and not snapshot.quote_issue
    quote_date = snapshot.quote_date
    if quote_date is None and snapshot.quote_as_of:
        quote_date = snapshot.quote_as_of.astimezone(EASTERN).date()
    return {
        "ok": bool(snapshot.puts) and (snapshot.quote_setup_required or usable),
        "expiry": snapshot.expiry,
        "contracts": len(snapshot.puts),
        "quote_date": quote_date,
        "two_sided_quotes": quotes,
        "vendor_ivs": ivs,
        "fallback": snapshot.quote_fallback,
        "quote_setup_required": snapshot.quote_setup_required,
        "source": snapshot.source,
    }


def _due(path: Path, when: str, required_jobs: set[str]) -> bool:
    previous = _read_status(path)
    return (previous.get("scheduled_for") != when or previous.get("status") != "complete"
            or set(previous.get("sections", {})) != required_jobs)


def _record(path: Path, now: datetime, due: str, sections: dict) -> bool:
    ok = all(section["ok"] for section in sections.values())
    _write_status(path, {
        "started_at": now.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "scheduled_for": due,
        "status": "complete" if ok else "partial",
        "sections": sections,
    })
    return ok


def run(cache_dir: Path, *, if_due: bool = False, options_only: bool = False) -> int:
    now = datetime.now(UTC)
    evening = latest_scheduled_run(now).isoformat()
    option_slot = latest_options_run(now).isoformat()
    daily_path = cache_dir / "daily-refresh.json"
    options_path = cache_dir / "options-refresh.json"
    daily_jobs = {"puts": _puts, "market": _market, "calendar": _calendar, "earnings": _earnings}
    # Only refresh local installations where someone has opened the screener.
    if not options_only and (cache_dir / "screener").is_dir():
        from backend.screener.scan import build_snapshot

        def screen() -> dict:
            snapshot = build_snapshot(cache_dir)
            return {"ok": True, "as_of": snapshot["as_of"], "stocks": len(snapshot["stocks"])}

        daily_jobs["screener"] = screen
    full = not options_only and (not if_due or _due(daily_path, evening, set(daily_jobs)))
    options = not if_due or _due(options_path, option_slot, {"puts"})
    if not full and not options:
        return 0

    jobs = daily_jobs if full else {"puts": _puts}
    sections = {}
    for name, refresh in jobs.items():
        try:
            sections[name] = refresh()
        except Exception as exc:
            sections[name] = {"ok": False, "error": type(exc).__name__}

    # When both triggers were missed, one quote fetch satisfies both runs.
    ok = True
    if options:
        ok = _record(options_path, now, option_slot, {"puts": sections["puts"]})
    if full:
        ok = _record(daily_path, now, evening, sections) and ok
    return 0 if ok else 1


async def maintain_hosted_cache(cache_dir: Path, stop: asyncio.Event) -> None:
    """Catch up on startup, then run the same jobs as the desktop scheduler."""
    previous_slot = None
    attempts = 0
    while not stop.is_set():
        started = datetime.now(UTC)
        slot = max(latest_options_run(started), latest_scheduled_run(started))
        if slot != previous_slot:
            attempts = 0
            previous_slot = slot
        attempts += 1
        try:
            status = await asyncio.to_thread(run, cache_dir, if_due=True)
        except Exception:
            log.exception("Hosted dashboard refresh failed")
            status = 1
        wake = next_refresh_time(started).astimezone(UTC)
        delay = max(0, (wake - datetime.now(UTC)).total_seconds())
        if status and attempts < 3:
            delay = min(delay, 15 * 60)
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=delay)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-due", action="store_true", help="skip a completed weekday refresh")
    parser.add_argument("--options-only", action="store_true", help="update just the default QQQ option chain")
    args = parser.parse_args()
    raise SystemExit(run(Settings.from_env().cache_dir, if_due=args.if_due, options_only=args.options_only))
