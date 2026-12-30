"""Optionally fill technical history after the stock and ETF directories have been published."""
from __future__ import annotations

import argparse
import json
import logging
import math
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import zip_longest
from time import monotonic, sleep

from backend.cache import DiskCache
from backend.market.indicators import valid_price
from backend.market.sessions import EASTERN, latest_close_check
from backend.settings import Settings
from .market import market_page
from .market_cache import _read, current_directory
from .rolling import throttled

BATCH = 10
PACE = 3
BACKOFF = 15
MAX_ATTEMPTS = 2
LOCK = "screener-warm-history.sqlite3"


def _batches(snapshot, asset, stored, failed):
    key = "S162" if asset == "stock" else "E107"
    fresh, retry = [], []
    skipped = False
    for row in snapshot["rows"]:
        symbol = row["symbol"]
        if symbol in stored or not valid_price(row.get("price")):
            continue
        attempts = failed.get((symbol, row["exchange"], row["price"]), 0)
        if attempts >= MAX_ATTEMPTS:
            skipped = True
            continue
        size = row["metrics"].get(key)
        queue = retry if attempts else fresh
        queue.append((-(size if valid_price(size) else 0), symbol, row["exchange"], row["price"]))
    ordered = sorted(fresh) + sorted(retry)
    return [(asset, ordered[i:i + BATCH]) for i in range(0, len(ordered), BATCH)], skipped


def _local_items(cache, local, day, asset, batch):
    # A prior run may have stopped between the local index write and the
    # upload. Only reuse patches matching this session, venue and price.
    directory = current_directory(cache, local, day, asset)
    group = [s for _, s, venue, price in batch if s in directory and directory[s][:2] == [venue, price]]
    if not group:
        return {}, [], directory
    saved = _read(cache, local, day, "history", asset, directory, group)
    return {s: json.loads(v) for s, v in saved.items()}, [s for s in group if s not in saved], directory


def warm_history(cache: DiskCache, now: datetime, *, seconds=600) -> dict:
    """Limit new work to the time budget. An in-flight market page may finish afterwards."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be finite and positive")
    started = monotonic()
    origin = now.astimezone(UTC)
    day = latest_close_check(now).date()
    stamp = day.isoformat()
    result = {"as_of": stamp, "stock": 0, "etf": 0, "batches": 0, "reason": "complete"}

    def current(*, finishing=False):
        # Advance the supplied clock even if the local wall clock changes during a run.
        elapsed = monotonic() - started
        local = (origin + timedelta(seconds=elapsed)).astimezone(EASTERN)
        if latest_close_check(local).date() != day:
            result["reason"] = "session changed"
        elif elapsed >= seconds and not finishing:
            result["reason"] = "time limit"
        else:
            return local
        return None

    cache.root.mkdir(parents=True, exist_ok=True)
    # Never hold a writer lock on the screener's page index during provider requests.
    with closing(sqlite3.connect(cache.root / LOCK, timeout=0)) as lock, lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return {**result, "reason": "already running"}
            raise

        from .neon_store import load_market, store_page, stored_symbols

        # Persist only misses. The next runner starts with unseen symbols, then
        # gives each failed listing one retry for this session and quote.
        lock.execute("""CREATE TABLE IF NOT EXISTS deferred (
            session TEXT, asset TEXT, symbol TEXT, venue TEXT, price REAL, attempts INTEGER,
            PRIMARY KEY (session, asset, symbol, venue, price)) WITHOUT ROWID""")
        lock.execute("DELETE FROM deferred WHERE session <> ?", (stamp,))
        queues = []
        for asset in ("stock", "etf"):
            local = current()
            if local is None:
                return result
            snapshot = load_market(cache, local, asset)
            if current() is None:
                return result
            if (not snapshot or snapshot.get("stale") or snapshot["asset"] != asset
                    or snapshot["as_of"] != stamp):
                continue
            failed = {(s, venue, price): n for s, venue, price, n in lock.execute(
                "SELECT symbol, venue, price, attempts FROM deferred WHERE asset=?", (asset,)
            )}
            batches, skipped = _batches(snapshot, asset, stored_symbols(cache, day, asset, "history"), failed)
            if skipped:
                result["reason"] = "retry limit"
            queues.append(batches)

        if not queues:
            return {**result, "reason": "no current directory"}
        severe = 0
        next_fetch = started
        interleaved = (entry for pair in zip_longest(*queues) for entry in pair if entry)
        for asset, batch in interleaved:
            delay = next_fetch - monotonic()
            if delay > 0:
                if next_fetch - started >= seconds:
                    return {**result, "reason": "time limit"}
                sleep(delay)
            local = current()
            if local is None:
                return result
            # Check the index after pacing so an interactive request that
            # completed during the wait does not trigger a duplicate fetch.
            items, missing, directory = _local_items(cache, local, day, asset, batch)
            if missing:
                local = current()
                if local is None:
                    return result
                try:
                    page = market_page(cache, local, day, ",".join(missing), "history", asset, directory=directory)
                except Exception as exc:
                    if throttled(exc):
                        return {**result, "reason": "throttled"}
                    raise
                result["batches"] += 1
                if (page["asset"] != asset or page["as_of"] != stamp
                        or not page["items"].keys() <= set(missing)):
                    raise ValueError("Mismatched screener history page")
                # Partial patches serve unaffected filters immediately but
                # must not advance the published coverage or skip a retry.
                complete = {s: item for s, item in page["items"].items() if not item.get("missing")}
                items.update(complete)
                # Keep successes from an interrupted batch. A provider-wide
                # limit does not spend individual symbols' retry allowance.
                failed_symbols = set(missing) - complete.keys()
                if page.get("throttled"):
                    result["reason"] = "throttled"
                elif failed_symbols:
                    result["reason"] = "partial pages"
                    lock.executemany("""INSERT INTO deferred VALUES (?, ?, ?, ?, ?, 1)
                        ON CONFLICT DO UPDATE SET attempts=attempts+1""", [
                            (stamp, asset, s, *directory[s][:2]) for s in failed_symbols
                        ])
                # A single bad quote should not stop a market-wide pass. Slow
                # down on omissions, and stop on two consecutive widespread failures.
                severe = severe + 1 if len(failed_symbols) * 2 >= len(missing) else 0
                pace = BACKOFF if severe else PACE * 2 if failed_symbols else PACE
                next_fetch = monotonic() + pace
            # The runner is ephemeral. Finish publishing the last requested
            # batch even if its fetch crossed the budget, never a session change.
            if current(finishing=True) is None:
                return result
            if items:
                store_page(cache, day, asset, "history", items, directory)
                result[asset] += len(items)
            if result["reason"] == "throttled" or severe >= 2:
                return result
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=600, help="Time budget for new work (default 600).")
    args = parser.parse_args(argv)
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        cache = DiskCache(Settings.from_env().cache_dir)
        result = warm_history(cache, datetime.now(EASTERN), seconds=args.seconds)
        if sys.stdout:
            print(f"Technical history {result['as_of']} ({result['reason']}) | "
                  f"Stocks {result['stock']} | ETFs {result['etf']}")
    except Exception:
        if sys.stderr:
            print("Technical history update failed. Retry after checking the configuration.", file=sys.stderr)
        return 1
    finally:
        logging.disable(previous)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
