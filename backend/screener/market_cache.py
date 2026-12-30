"""Read-through index of previously computed, session-bound screener pages.

Run `python -m backend.screener.market_cache` to index existing local files offline.
Daily publication reads the existing index without scanning individual cache files.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime

from fastapi import HTTPException, Response

from backend.cache import DiskCache
from backend.market.sessions import EASTERN, latest_close_check
from .details import DETAILS, clean_details, decorate, detail_key
from .history_projection import HistoryProjection

log = logging.getLogger(__name__)
DATABASE = "screener-market-v1.sqlite3"
HISTORY = "screener-history-v1"


def current_directory(cache: DiskCache, now: datetime, as_of: date, asset: str) -> dict:
    directory = cache.get_json("screener-directory-v1", f"{asset}:{as_of}", max_age_seconds=7 * 86400)
    if not directory or as_of != latest_close_check(now).date():
        raise HTTPException(409, "The market session changed. Refresh the screener.")
    return directory


def benchmark_close(cache, stamp):
    return cache.get_json(HISTORY, f"{stamp}:SPY:close", max_age_seconds=7 * 86400)


def bind_benchmark(cache, stamp, price):
    # Small shared basis for both assets. A corrected SPY close invalidates
    # stock and ETF histories without deleting any unrelated details.
    if price is not None and benchmark_close(cache, stamp) != price:
        cache.put_json(HISTORY, f"{stamp}:SPY:close", float(price))


def history_key(asset, stamp, symbol, row, benchmark):
    return f"{asset}:{stamp}:{symbol}:{row[0]}:{row[1]}:SPY:{benchmark}"


def _key(asset, stamp, kind, symbol, row, legacy=False, benchmark=None):
    if kind == "history":
        return history_key(asset, stamp, symbol, row, benchmark)
    venue, price, sector, prior = row
    return detail_key(asset, stamp, symbol, price, sector, None if legacy else venue, prior)


def _ttl(kind, now, day):
    return 900 if kind == "details" and now.date() == day else 86400


def save_patches(cache, asset, stamp, kind, directory, items, *, legacy=False):
    """Index the exact response, retaining the source file's age on a page cache hit."""
    namespace = HISTORY if kind == "history" else DETAILS
    rows = []
    for symbol, item in items.items():
        if not item or symbol not in directory:
            continue
        if kind == "history" and item.get("missing"):
            continue
        key = _key(asset, stamp, kind, symbol, directory[symbol], legacy, item.get("benchmark"))
        try:
            saved = cache._path(namespace, key).stat().st_mtime
        except OSError:
            saved = time.time()
        try:
            payload = json.dumps(item, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            continue
        basis = _key(asset, stamp, kind, symbol, directory[symbol]) if legacy else key
        rows.append((stamp, asset, kind, symbol, basis, saved, payload))
    if not rows:
        return
    try:
        with closing(sqlite3.connect(cache.root / DATABASE, timeout=0.3)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS patches (
                session TEXT, asset TEXT, kind TEXT, symbol TEXT, basis TEXT,
                saved REAL, payload TEXT NOT NULL CHECK(json_valid(payload)),
                PRIMARY KEY(session, asset, kind, symbol)
            ) WITHOUT ROWID""")
            db.execute("DELETE FROM patches WHERE session < ?", (stamp,))
            db.executemany("""INSERT INTO patches VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session, asset, kind, symbol) DO UPDATE SET
                basis=excluded.basis, saved=excluded.saved, payload=excluded.payload
                WHERE excluded.basis != patches.basis OR excluded.saved >= patches.saved""", rows)
    except (OSError, sqlite3.Error):
        log.debug("Could not index screener pages", exc_info=True)


def regular_detail_payload(payload: str, asset: str, symbol: str) -> str:
    """Strip obsolete session metrics from older local and remote cache entries."""
    item = json.loads(payload)
    clean = clean_details(asset, symbol, item)
    return payload if clean is item else json.dumps(clean, separators=(",", ":"), allow_nan=False)


def _read(cache, now, as_of, kind, asset, directory, symbols=None, *, projection: HistoryProjection | None = None):
    stamp = as_of.isoformat()
    benchmark = benchmark_close(cache, stamp) if kind == "history" else None
    path = cache.root / DATABASE
    records = {}
    try:
        if path.is_file():
            cutoff = time.time() - _ttl(kind, now, as_of)
            payload_sql, args = projection.sql(postgres=False) if projection else ("payload", [])
            query = f"""SELECT symbol, basis, {payload_sql} FROM patches
                       WHERE session=? AND asset=? AND kind=? AND saved>=?"""
            args.extend([stamp, asset, kind, cutoff])
            if symbols:
                query += " AND symbol IN (" + ",".join("?" for _ in symbols) + ")"
                args.extend(symbols)
            with closing(sqlite3.connect(path, timeout=0.3)) as db:
                for symbol, basis, payload in db.execute(query, args):
                    if symbol in directory and basis == _key(asset, stamp, kind, symbol, directory[symbol], benchmark=benchmark):
                        records[symbol] = regular_detail_payload(payload, asset, symbol) if kind == "details" else payload
    except (OSError, sqlite3.Error):
        log.debug("Could not read screener index", exc_info=True)
        return {}
    return records


def complete_details(cache, now, as_of, asset, directory, symbols):
    """Visible rows can request a page directly, including before a full-market read."""
    records = _read(cache, now, as_of, "details", asset, directory, symbols)
    items = {symbol: json.loads(payload) for symbol, payload in records.items()}
    return {symbol: item for symbol, item in items.items() if not item.get("missing")}


def cached_market(cache: DiskCache, now: datetime, as_of: date, kind: str, asset: str,
                  projection: HistoryProjection | None = None) -> Response:
    """One indexed read, without a provider request or per-symbol file lookups."""
    directory = current_directory(cache, now, as_of, asset)
    records = _read(cache, now, as_of, kind, asset, directory, projection=projection)
    from .neon_store import restore_pages
    restore_pages(cache, now, as_of, kind, asset, directory, records, projection)
    # Only join pre-encoded, validated JSON. Re-encoding years of chart data is expensive.
    items = ",".join(json.dumps(symbol) + ":" + payload for symbol, payload in records.items())
    header = {"asset": asset, "as_of": as_of.isoformat()}
    if projection:
        header.update(fields=projection.fields, previous=projection.previous)
    body = json.dumps(header, separators=(",", ":"))[:-1] + ',"items":{' + items + '}}'
    return Response(content=body, media_type="application/json")


def _matches_legacy_venue(metrics, row):
    """Old cache keys omitted the exchange. Verify it against the directory."""
    source = metrics.get("S005") or metrics.get("E007")
    venues = {"NYSEArca": "NYSE Arca", "Cboe US": "Cboe BZX",
              "NasdaqGM": "NASDAQ", "NasdaqGS": "NASDAQ", "NasdaqCM": "NASDAQ"}
    return venues.get(source, source) == row[0]


def seed(cache: DiskCache, now: datetime, asset: str, kind: str) -> None:
    """Rebuild the index from local files, with no upstream fetches."""
    from .market import add_growth

    day = latest_close_check(now).date()
    stamp = day.isoformat()
    directory = current_directory(cache, now, day, asset)
    benchmark = benchmark_close(cache, stamp) if kind == "history" else None
    namespace = HISTORY if kind == "history" else DETAILS
    files = {p.name for p in (cache.root / namespace).glob("*.cache")}
    for legacy in ([False, True] if kind == "details" else [False]):
        items = {}
        for symbol, row in directory.items():
            key = _key(asset, stamp, kind, symbol, row, legacy, benchmark)
            if cache._path(namespace, key).name not in files:
                continue
            item = cache.get_json(namespace, key, max_age_seconds=_ttl(kind, now, day))
            if not isinstance(item, dict) or not isinstance(item.get("metrics"), dict):
                continue
            if kind == "details":
                if legacy and not _matches_legacy_venue(item["metrics"], row):
                    continue
                item = decorate(asset, stamp, symbol, item)
            items[symbol] = item
        if kind == "details" and asset == "stock":
            add_growth(cache, stamp, directory, items)
        save_patches(cache, asset, stamp, kind, directory, items, legacy=legacy)


if __name__ == "__main__":
    from backend.settings import Settings

    cache = DiskCache(Settings.from_env().cache_dir)
    now = datetime.now(EASTERN)
    for asset in ("stock", "etf"):
        for kind in ("history", "details"):
            try:
                seed(cache, now, asset, kind)
                day = latest_close_check(now).date()
                directory = current_directory(cache, now, day, asset)
                print(asset, kind, len(_read(cache, now, day, kind, asset, directory)))
            except HTTPException as exc:
                print(asset, kind, exc.detail)
