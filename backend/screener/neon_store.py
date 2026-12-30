"""Neon-backed daily publication for the local stock and ETF screener."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from math import isfinite
from urllib.parse import urlsplit

import certifi
import psycopg
from psycopg.types.json import Jsonb

from backend.cache import DiskCache
from backend.market.sessions import DAY, latest_close_check, regular_close, trading_day
from backend.settings import Settings, screener_database_url
from . import market_cache
from .history_projection import HistoryProjection
from .market import bind_directory, market_snapshot

log = logging.getLogger(__name__)
ASSETS = ("stock", "etf")
# Coordinate independent app, scheduler and enrichment processes on the same DB.
_LOCK = 376810923
_SNAPSHOT = "screener-neon-v2"


def configured(cache: DiskCache) -> bool:
    # Isolated/offline caches never publish into the configured production DB.
    return cache.root.resolve() == Settings.from_env().cache_dir.resolve() and bool(screener_database_url())


def _connect(cache):
    if not configured(cache):
        raise RuntimeError("Screener database not configured for this cache.")
    uri = screener_database_url()
    parsed = urlsplit(uri)
    if (parsed.scheme not in ("postgresql", "postgres") or not (parsed.hostname or "").endswith(".neon.tech")
            or parsed.path != "/vane"):
        raise ValueError("Expected a Neon connection for the vane database.")
    return psycopg.connect(uri, sslmode="verify-full", sslrootcert=certifi.where(),
                           channel_binding="require", connect_timeout=8, prepare_threshold=None,
                           application_name="vane_screener")


def _next_check(day: date) -> str:
    day += DAY
    while not trading_day(day):
        day += DAY
    return (regular_close(day) + timedelta(minutes=23)).isoformat()


def _validate(snapshot, day, asset):
    rows = snapshot["rows"]
    priced = [r for r in rows if r["price"] is not None]
    if (snapshot["as_of"] != day.isoformat() or snapshot["asset"] != asset or snapshot["stale"]
            or len(rows) != snapshot["universe_size"] or len({r["symbol"] for r in rows}) != len(rows)
            or not priced or len(priced) != snapshot["directory"]["priced"] or len(priced) < len(rows) * .70
            or any(not isfinite(r["price"]) or r["price"] <= 0 for r in priced)
            or any("bulk quote requests failed" in w for w in snapshot["warnings"])):
        raise ValueError("Incomplete or mismatched market snapshot.")


def _counts(db, day):
    # A manifest alone cannot certify a complete publication.
    rows = db.execute("""
        SELECT s.asset, count(d.symbol)
        FROM vane.screener_sessions s JOIN vane.screener_daily d USING (asset, as_of)
        WHERE s.as_of = %s GROUP BY s.as_of, s.asset
        HAVING count(d.symbol) = (s.metadata #>> '{directory,priced}')::int
           AND count(d.symbol) + jsonb_array_length(s.unpriced) = (s.metadata->>'universe_size')::int
    """, (day,)).fetchall()
    return {asset + "s": count for asset, count in rows if count}


def _stage(db, cache, now, day, report):
    asset = report["asset"]
    directory = market_cache.current_directory(cache, now, day, asset)
    history = market_cache._read(cache, now, day, "history", asset, directory)
    details = market_cache._read(cache, now, day, "details", asset, directory)
    unpriced = []
    with db.cursor().copy("COPY staged (asset, symbol, listing, history_patch, details_patch) FROM STDIN") as cp:
        for row in report["rows"]:
            symbol = row["symbol"]
            if row["price"] is None:
                unpriced.append(row)
                continue
            basis = [row["exchange"], row["price"], row["sector"], row["previous"].get("S038")]
            if directory.get(symbol) != basis:
                raise ValueError("Listing changed during publication.")
            cp.write_row((asset, symbol, Jsonb(row), history.get(symbol), details.get(symbol)))
    metadata = {k: v for k, v in report.items() if k != "rows"}
    db.execute("""
        INSERT INTO vane.screener_sessions (as_of, asset, metadata, unpriced) VALUES (%s,%s,%s,%s)
        ON CONFLICT (as_of,asset) DO UPDATE SET metadata=excluded.metadata, unpriced=excluded.unpriced,
                                                published_at=clock_timestamp()
    """, (day, asset, Jsonb(metadata), Jsonb(unpriced)))


def _publish(db, day):
    # Keep previously computed patches on a manual same-session refresh only
    # when their input values still match. Older dates are never carried over.
    db.execute("""
        UPDATE staged s SET
            history_patch=coalesce(s.history_patch, d.history_patch),
            details_patch=coalesce(s.details_patch, CASE WHEN d.sector=s.listing->>'sector'
                AND d.listing #> '{previous,S038}' IS NOT DISTINCT FROM s.listing #> '{previous,S038}'
                THEN d.details_patch END)
        FROM vane.screener_daily d
        WHERE d.as_of=%s AND d.asset=s.asset AND d.symbol=s.symbol
          AND d.exchange=s.listing->>'exchange' AND d.price=(s.listing->>'price')::numeric
    """, (day,))
    # A correction to SPY changes every Beta, including stocks whose own
    # quotes are unchanged. Discard legacy unversioned patches as well.
    db.execute("""
        UPDATE staged SET history_patch=NULL
        WHERE history_patch IS NOT NULL AND (
            history_patch #>> '{benchmark}' IS NULL OR
            (history_patch #>> '{benchmark}')::numeric IS DISTINCT FROM (
                SELECT (listing->>'price')::numeric FROM staged WHERE asset='etf' AND symbol='SPY'
            )
        )
    """)
    db.execute("DELETE FROM vane.screener_daily WHERE as_of=%s AND listing <> '{}'::jsonb", (day,))
    db.execute("""
        INSERT INTO vane.screener_daily (as_of, asset, symbol, name, exchange, sector, price, listing,
            history_patch, details_patch, history_checked_at, details_checked_at, metrics)
        SELECT %s, asset, symbol, listing->>'name', listing->>'exchange', listing->>'sector',
               (listing->>'price')::numeric, listing, history_patch, details_patch,
               CASE WHEN history_patch IS NOT NULL THEN now() END,
               (details_patch->>'retrieved')::timestamptz,
               jsonb_strip_nulls(coalesce(details_patch->'metrics','{}')) ||
               jsonb_strip_nulls(coalesce(history_patch->'metrics','{}')) ||
               jsonb_strip_nulls(listing->'metrics')
        FROM staged
    """, (day,))
    # Bound the rolling cache to two published sessions, leaving other tables alone.
    db.execute("""
        WITH retired AS (
            DELETE FROM vane.screener_sessions WHERE as_of IN (
                SELECT DISTINCT as_of FROM vane.screener_sessions ORDER BY as_of DESC OFFSET 2
            ) RETURNING as_of, asset
        )
        DELETE FROM vane.screener_daily d USING retired r
        WHERE d.as_of=r.as_of AND d.asset=r.asset AND d.listing <> '{}'::jsonb
    """)


def sync_market(cache: DiskCache, now: datetime, *, force: bool = False) -> dict:
    """Fetch outside the DB transaction. Both asset classes become visible at once."""
    day = latest_close_check(now).date()
    if not force:
        with _connect(cache) as db:
            counts = _counts(db, day)
            if len(counts) == len(ASSETS):
                return dict(as_of=day.isoformat(), updated=False, **counts)
    reports = []
    for asset in ASSETS:
        report = market_snapshot(cache, now, force, asset)
        if not force:
            try:
                _validate(report, day, asset)
            except ValueError:
                # A failed quote batch may itself have been cached for this session.
                report = market_snapshot(cache, now, True, asset)
        _validate(report, day, asset)
        reports.append(report)
    with _connect(cache) as db:
        db.execute("SET LOCAL statement_timeout='90s'")
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
        counts = _counts(db, day)
        if not force and len(counts) == len(ASSETS):
            return dict(as_of=day.isoformat(), updated=False, **counts)
        # A clean runner has no prior local files to defend against quote loss.
        for report in reports:
            previous = counts.get(report["asset"] + "s", 0)
            if report["directory"]["priced"] < previous * .98:
                raise ValueError("Same-session price coverage dropped unexpectedly.")
        db.execute("""CREATE TEMP TABLE staged (
            asset text, symbol text, listing jsonb, history_patch jsonb, details_patch jsonb,
            PRIMARY KEY (asset,symbol)
        ) ON COMMIT DROP""")
        for report in reports:
            _stage(db, cache, now, day, report)
        _publish(db, day)
        counts = _counts(db, day)
        if len(counts) != len(ASSETS):
            raise ValueError("Published totals did not match the exchange directories.")
    return dict(as_of=day.isoformat(), updated=True, **counts)


def load_market(cache: DiskCache, now: datetime, asset: str) -> dict | None:
    """Read a coherent publication, reusing its local copy only for the same version."""
    day = latest_close_check(now).date()
    with _connect(cache) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        record = db.execute("""
            SELECT published_at, metadata || jsonb_build_object('spy_close', (
                SELECT price FROM vane.screener_daily WHERE as_of=s.as_of AND asset='etf' AND symbol='SPY'
            ))
            FROM vane.screener_sessions s WHERE as_of=%s AND asset=%s
        """, (day, asset)).fetchone()
        if not record:
            return None
        published, report = record
        key = f"{day}:{asset}"
        saved = cache.get_json(_SNAPSHOT, key, max_age_seconds=7 * 86400)
        if saved and saved.get("published") == published.isoformat():
            rows = saved["report"]["rows"]
        else:
            order = "market_cap" if asset == "stock" else "fund_assets"
            rows = [item for (item,) in db.execute(f"""
                SELECT listing FROM vane.screener_daily
                WHERE as_of=%s AND asset=%s ORDER BY {order} DESC NULLS LAST, symbol
            """, (day, asset))]
            rows.extend(db.execute("""
                SELECT unpriced FROM vane.screener_sessions WHERE as_of=%s AND asset=%s
            """, (day, asset)).fetchone()[0])
            report["rows"] = rows
            _validate(report, day, asset)
            cache.put_json(_SNAPSHOT, key, {"published": published.isoformat(), "report": report})
    report["rows"] = rows
    _validate(report, day, asset)
    market_cache.bind_benchmark(cache, str(day), report.pop("spy_close", None))
    bind_directory(cache, asset, day.isoformat(), rows)
    report["directory"].update(source="neon", next_check=_next_check(day))
    return report


def directory_snapshot(cache, now, refresh, asset):
    if not configured(cache):
        return market_snapshot(cache, now, refresh, asset)
    try:
        report = None if refresh else load_market(cache, now, asset)
        if not report:
            sync_market(cache, now, force=refresh)
            report = load_market(cache, now, asset)
        if report:
            return report
    except Exception as exc:
        log.warning("Screener publication unavailable (%s)", type(exc).__name__)
    # Local data stays usable through an outage. Don't claim the DB served it.
    day = latest_close_check(now).date()
    saved = cache.get_json(_SNAPSHOT, f"{day}:{asset}", max_age_seconds=7 * 86400)
    try:
        report = saved["report"]
        _validate(report, day, asset)
        market_cache.bind_benchmark(cache, str(day), report.pop("spy_close", None))
        bind_directory(cache, asset, day.isoformat(), report["rows"])
    except (TypeError, ValueError, KeyError):
        report = market_snapshot(cache, now, refresh, asset)
    report["directory"].update(source="local", next_check=(now + timedelta(minutes=5)).isoformat())
    return report


def _columns(kind):
    if kind not in ("history", "details"):
        raise ValueError("Unknown market dataset.")
    return kind + "_patch", kind + "_checked_at"


def _benchmark_guard(kind):
    # Keep the comparison inside the same statement as the read. Old
    # unversioned patches cannot satisfy a compact query or skip warming.
    if kind != "history":
        return ""
    return """AND (history_patch #>> '{benchmark}')::numeric = (
        SELECT price FROM vane.screener_daily WHERE as_of=d.as_of AND asset='etf' AND symbol='SPY'
    )"""


def stored_symbols(cache, as_of, asset, kind):
    patch, _ = _columns(kind)
    with _connect(cache) as db:
        return {s for (s,) in db.execute(f"""
            SELECT symbol FROM vane.screener_daily d
            WHERE as_of=%s AND asset=%s AND {patch} IS NOT NULL
              {_benchmark_guard(kind)}
        """, (as_of, asset))}


def store_page(cache, as_of, asset, kind, items, directory):
    """Persist one validated page, including its exact basis and source freshness."""
    if kind == "history":
        items = {symbol: item for symbol, item in items.items() if not item.get("missing")}
    if not items:
        return
    patch, checked = _columns(kind)
    payload = {s: {"basis": directory[s], "item": item} for s, item in items.items()}
    history = "i.value->'item'" if kind == "history" else "d.history_patch"
    details = "i.value->'item'" if kind == "details" else "d.details_patch"
    # A background upload may finish after a same-session republish.
    guard = """AND (i.value #>> '{item,benchmark}')::numeric = (
        SELECT price FROM vane.screener_daily WHERE as_of=d.as_of AND asset='etf' AND symbol='SPY'
    )""" if kind == "history" else ""
    with _connect(cache) as db:
        db.execute("SET LOCAL statement_timeout='10s'")
        db.execute("SELECT pg_advisory_xact_lock_shared(%s)", (_LOCK,))
        db.execute(f"""
            UPDATE vane.screener_daily d SET
                {patch}=i.value->'item',
                {checked}=coalesce((i.value #>> '{{item,retrieved}}')::timestamptz, now()),
                metrics=jsonb_strip_nulls(coalesce(({details})->'metrics','{{}}')) ||
                        jsonb_strip_nulls(coalesce(({history})->'metrics','{{}}')) ||
                        jsonb_strip_nulls(d.listing->'metrics')
            FROM jsonb_each(%s) AS i
            WHERE d.as_of=%s AND d.asset=%s AND d.symbol=i.key
              {guard}
              AND d.exchange=i.value #>> '{{basis,0}}' AND d.price=(i.value #>> '{{basis,1}}')::numeric
              AND d.sector=i.value #>> '{{basis,2}}'
              AND (d.listing #> '{{previous,S038}}') IS NOT DISTINCT FROM nullif(i.value #> '{{basis,3}}','null')
              AND d.{patch} IS DISTINCT FROM i.value->'item'
              AND (d.{checked} IS NULL OR i.value #>> '{{item,retrieved}}' IS NULL
                   OR d.{checked} <= (i.value #>> '{{item,retrieved}}')::timestamptz)
        """, (Jsonb(payload), as_of, asset))


def publish_page(cache, as_of, asset, kind, items, directory):
    """A failed background upload never invalidates the local page."""
    try:
        store_page(cache, as_of, asset, kind, items, directory)
    except Exception as exc:
        log.warning("Could not persist screener page (%s)", type(exc).__name__)


def restore_pages(cache, now, as_of, kind, asset, directory, records, projection: HistoryProjection | None = None):
    """Restore only remote results missing from this computer's valid SQLite index."""
    if not configured(cache):
        return
    patch, checked = _columns(kind)
    payload_sql, params = projection.sql(postgres=True) if projection else (f"{patch}::text", [])
    # History is immutable for a fixed session, listing and benchmark close. Details
    # retain the same freshness rules as the local cache.
    cutoff = now - timedelta(seconds=market_cache._ttl(kind, now, as_of)) if kind == "details" else None
    try:
        with _connect(cache) as db:
            for symbol, venue, price, sector, prior, payload in db.execute(f"""
                SELECT symbol, exchange, price::float8, sector, listing #> '{{previous,S038}}', {payload_sql}
                FROM vane.screener_daily d
                WHERE as_of=%s AND asset=%s AND {patch} IS NOT NULL
                  {_benchmark_guard(kind)}
                  AND NOT (symbol = ANY(%s::text[]))
                  AND (%s::timestamptz IS NULL OR {checked} >= %s)
            """, (*params, as_of, asset, list(records), cutoff, cutoff)):
                if directory.get(symbol) == [venue, price, sector, prior]:
                    records[symbol] = market_cache.regular_detail_payload(payload, asset, symbol) if kind == "details" else payload
    except Exception as exc:
        log.warning("Could not read shared screener pages (%s)", type(exc).__name__)
