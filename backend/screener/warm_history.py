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

BATCH = 10
PACE = 3
BACKOFF = 15
LOCK = "screener-warm-history.sqlite3"


def _batches(snapshot, asset, stored):
    key = "S162" if asset == "stock" else "E107"
    sizes = {}
    for row in snapshot["rows"]:
        symbol = row["symbol"]
        if symbol in stored or not valid_price(row.get("price")):
            continue
        size = row["metrics"].get(key)
        sizes[symbol] = (-(size if valid_price(size) else 0), symbol, row["exchange"], row["price"])
    ordered = sorted(sizes.values())
    return [(asset, ordered[i:i + BATCH]) for i in range(0, len(ordered), BATCH)]


def _local_items(cache, local, day, asset, batch):
    # A prior run may have stopped between the local index write and the
    # upload. Only reuse patches matching this session, venue and price.
    directory = current_directory(cache, local, day, asset)
    group = [s for _, s, venue, price in batch if s in directory and directory[s][:2] == [venue, price]]
    if not group:
        return {}, [], directory
    saved = _read(cache, local, day, "history", asset, directory, group)
    return {s: json.loads(v) for s, v in saved.items()}, [s for s in group if s not in saved], directory


def _throttled(exc):
    return (getattr(exc, "status_code", None) == 429
            or getattr(getattr(exc, "response", None), "status_code", None) == 429
            or type(exc).__name__ == "YFRateLimitError")


def warm_history(cache: DiskCache, now: datetime, *, seconds=600) -> dict:
    """Limit new work to the time budget. An in-flight market page may finish afterwards."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be finite and positive")
    started = monotonic()
    origin = now.astimezone(UTC)
    day = latest_close_check(now).date()
    stamp = day.isoformat()
    result = {"as_of": stamp, "stock": 0, "etf": 0, "batches": 0, "reason": "complete"}

    def current():
        # Advance the supplied clock even if the local wall clock changes during a run.
        elapsed = monotonic() - started
        local = (origin + timedelta(seconds=elapsed)).astimezone(EASTERN)
        if latest_close_check(local).date() != day:
            result["reason"] = "session changed"
        elif elapsed >= seconds:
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
            queues.append(_batches(snapshot, asset, stored_symbols(cache, day, asset, "history")))

        if not queues:
            return {**result, "reason": "no current directory"}
        partials = 0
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
                    if _throttled(exc):
                        return {**result, "reason": "throttled"}
                    raise
                result["batches"] += 1
                if (page["asset"] != asset or page["as_of"] != stamp
                        or not page["items"].keys() <= set(missing)):
                    raise ValueError("Mismatched screener history page")
                items.update(page["items"])
                # Per-symbol feed failures also surface as missing items.
                partials = partials + 1 if len(page["items"]) < len(missing) else 0
                if partials:
                    result["reason"] = "partial pages"
                next_fetch = monotonic() + (BACKOFF if partials else PACE)
            local = current()
            if local is None:
                return result
            if items:
                store_page(cache, day, asset, "history", items, directory)
                result[asset] += len(items)
            if partials >= 2:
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
