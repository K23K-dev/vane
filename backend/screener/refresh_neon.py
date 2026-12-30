"""Publish a settled stock and ETF session from GitHub Actions or a local CLI."""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta

from backend.cache import DiskCache
from backend.market.sessions import EASTERN, OPEN, latest_close_check, regular_close, session, trading_day
from backend.settings import Settings

STATE = "screener-neon-refresh.sqlite3"
SETTLE = timedelta(minutes=20)


def refresh(cache: DiskCache, now: datetime, *, force: bool = False) -> dict | None:
    """Skip open sessions, unsettled closes and sessions already confirmed locally."""
    local = now.astimezone(EASTERN)
    _, close = session(local)
    if not force and local < close + SETTLE:
        return None
    stamp = latest_close_check(local).date().isoformat()
    cache.root.mkdir(parents=True, exist_ok=True)
    # The scheduled task and a manual run may overlap. This separate writer lock
    # never blocks the screener's page cache and releases on process exit.
    with closing(sqlite3.connect(cache.root / STATE, timeout=0)) as db, db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return None
            raise
        db.execute("""CREATE TABLE IF NOT EXISTS last_success (
            id INTEGER PRIMARY KEY CHECK(id = 1), as_of TEXT, stocks INTEGER, etfs INTEGER
        )""")
        if not force and db.execute("SELECT as_of FROM last_success").fetchone() == (stamp,):
            return None

        from .neon_store import sync_market

        result = sync_market(cache, local, force=force)
        stocks, etfs = result["stocks"], result["etfs"]
        if result["as_of"] != stamp or not all(type(n) is int and n > 0 for n in (stocks, etfs)):
            raise ValueError("The completed screener session was not confirmed.")
        db.execute("INSERT OR REPLACE INTO last_success VALUES (1, ?, ?, ?)", (stamp, stocks, etfs))
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="Fetch fresh data for the latest completed session.")
    mode.add_argument("--scheduled", action="store_true",
                      help="Publish after settlement or resume the previous evening's histories before opening.")
    parser.add_argument("--warm-seconds", type=int, default=0,
                        help="Budget for optional technical history after a successful publication.")
    args = parser.parse_args(argv)
    # Driver and provider log messages can contain connection details. Report
    # only the confirmed session and counts, even when launched from a terminal.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        now = datetime.now(EASTERN)
        # The overnight pass can finish Friday's work on Saturday. Never publish
        # a new directory before the open or replay older weekends and holidays.
        overnight = args.scheduled and now.time() < OPEN and trading_day(now.date() - timedelta(days=1))
        if args.scheduled and not overnight and (
            not trading_day(now.date()) or now < regular_close(now.date()) + SETTLE
        ):
            if sys.stdout:
                print("No settled US equity session today yet. Skipping.")
            return 0
        cache = DiskCache(Settings.from_env().cache_dir)
        result = None if overnight else refresh(cache, now, force=args.force)
        if result and sys.stdout:
            action = "Updated" if result["updated"] else "Confirmed"
            print(f"{action} {result['as_of']} with {result['stocks']} stocks and {result['etfs']} ETFs.")
        # The warmer checks the published session and skips completed symbols,
        # even when the application or an earlier runner published it first.
        if (result or args.scheduled) and args.warm_seconds > 0:
            from .warm_history import warm_history
            try:
                stats = warm_history(cache, datetime.now(EASTERN), seconds=args.warm_seconds)
                if sys.stdout:
                    print(f"Technical histories added for {stats['stock']} stocks and {stats['etf']} ETFs "
                          f"({stats['reason']}).")
            except Exception:
                # The daily data has committed. On-demand pages can finish the work.
                if sys.stderr:
                    print("Optional technical history interrupted.", file=sys.stderr)
    except Exception as exc:
        if sys.stderr:
            # Log only a category, never a DSN, provider URL or exception text.
            print(f"Screener refresh failed ({type(exc).__name__}). Check feeds and database access.", file=sys.stderr)
        return 1
    finally:
        logging.disable(previous)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
