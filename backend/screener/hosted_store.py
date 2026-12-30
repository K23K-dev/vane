"""Read published screener sessions from Neon without a local cache or live feeds."""
from __future__ import annotations

import json
import logging
import os
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote, urlsplit

import certifi
import psycopg
from fastapi import HTTPException

from backend.market.sessions import EASTERN, latest_close_check
from .details import clean_details
from .history_projection import HistoryProjection
from .market_cache import _ttl
from .neon_store import ASSETS, _benchmark_guard, _columns, _next_check, _validate

log = logging.getLogger(__name__)
# Leave room for the response envelope and middleware even before compression.
_PAGE_BYTES = 3_800_000


def _connect():
    # Ignore URI query options. The hosted reader always verifies the Neon
    # endpoint and cannot inherit an alternate host or the publisher's DSN.
    uri = urlsplit(os.environ["VANE_SCREENER_READONLY_URL"])
    if (uri.scheme not in ("postgres", "postgresql") or uri.path != "/vane"
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+neon\.tech", uri.hostname or "")
            or not uri.username or not uri.password):
        raise ValueError("Invalid screener reader configuration.")
    return psycopg.connect(
        host=uri.hostname, port=uri.port or 5432, dbname="vane",
        user=unquote(uri.username), password=unquote(uri.password),
        sslmode="verify-full", sslrootcert=certifi.where(), channel_binding="require",
        connect_timeout=8, prepare_threshold=None, application_name="vane_screener_reader",
    )


@contextmanager
def _reader(asset: str):
    if asset not in ASSETS:
        raise HTTPException(422, "Choose stocks or ETFs.")
    try:
        with _connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout = '20s'")
            # A misconfigured publisher credential must fail even though this
            # transaction would reject writes. Check inherited and column grants.
            allowed = db.execute("""
                SELECT current_user = session_user
                   AND current_setting('transaction_read_only') = 'on'
                   AND NOT has_schema_privilege('vane', 'CREATE')
                   AND bool_and(has_table_privilege(rel, 'SELECT')
                       AND NOT has_table_privilege(rel, 'INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES')
                       AND NOT has_any_column_privilege(rel, 'INSERT, UPDATE, REFERENCES'))
                FROM (VALUES ('vane.screener_sessions'), ('vane.screener_daily')) AS tables(rel)
            """).fetchone()
            if allowed != (True,):
                raise PermissionError("Expected a read-only screener role.")
            yield db
    except HTTPException:
        raise
    except Exception as exc:
        # Database errors can include endpoint names, credentials or row data.
        log.warning("Hosted screener read failed (%s)", type(exc).__name__)
        raise HTTPException(503, "Published screener data is temporarily unavailable.") from None


def directory(asset: str) -> dict:
    """Serve the last complete publication even while a new close is pending."""
    with _reader(asset) as db:
        record = db.execute("""
            SELECT as_of, published_at, metadata, unpriced
            FROM vane.screener_sessions WHERE asset=%s ORDER BY as_of DESC LIMIT 1
        """, (asset,)).fetchone()
        if not record:
            raise HTTPException(503, "No screener session has been published yet.")
        day, published, report, unpriced = record
        order = "market_cap" if asset == "stock" else "fund_assets"
        rows = [listing for (listing,) in db.execute(f"""
            SELECT listing FROM vane.screener_daily
            WHERE as_of=%s AND asset=%s ORDER BY {order} DESC NULLS LAST, symbol
        """, (day, asset))]
        rows.extend(unpriced)
        report["rows"] = rows
        _validate(report, day, asset)
        now = datetime.now(EASTERN)
        latest = latest_close_check(now).date()
        if day > latest:
            raise ValueError("Published session is in the future.")
        report["stale"] = day < latest
        check = (now + timedelta(minutes=5)).isoformat() if report["stale"] else _next_check(day)
        report["directory"].update(source="neon", next_check=check, version=published.astimezone(UTC).isoformat())
        return report


def market_cache(asset: str, as_of: date, kind: str, projection: HistoryProjection | None = None, *,
                 after: str = "", version: str | None = None, series: bool = False) -> dict:
    """Read only requested columns, paging by symbol when responses grow large."""
    if kind not in ("history", "details") or (kind != "history" and (series or projection)):
        raise HTTPException(422, "Choose daily history or listing details.")
    patch, checked = _columns(kind)
    sql, args = projection.sql(postgres=True) if projection else (f"{patch}::text", [])
    if series:
        # Performance filters use adjusted prices without hundreds of technical values.
        base = f"({sql})::jsonb" if projection else """'{"metrics":{}}'::jsonb"""
        sql = f"({base} || jsonb_build_object('history', history_patch->'history'))::text"
    with _reader(asset) as db:
        latest = db.execute("""
            SELECT as_of, published_at FROM vane.screener_sessions
            WHERE asset=%s ORDER BY as_of DESC LIMIT 1
        """, (asset,)).fetchone()
        if not latest or latest[0] != as_of:
            raise HTTPException(409, "The market session changed. Refresh the screener.")
        current = latest[1].astimezone(UTC).isoformat()
        if version is not None and version != current:
            raise HTTPException(409, "The market session changed. Refresh the screener.")
        now = datetime.now(EASTERN)
        cutoff = now - timedelta(seconds=_ttl(kind, now, as_of)) if kind == "details" else None
        items = {}
        remaining = _PAGE_BYTES
        cursor = None
        # A server cursor limits the Neon transfer as well as the HTTP response.
        # Fetch compact indicator projections in larger batches than price arrays.
        with db.cursor(name="screener_cache") as records:
            records.itersize = 1500 if projection and not series else 200
            records.execute(f"""
                SELECT symbol, {sql} FROM vane.screener_daily d
                WHERE as_of=%s AND asset=%s AND symbol>%s AND {patch} IS NOT NULL
                  {_benchmark_guard(kind)}
                  AND (%s::timestamptz IS NULL OR {checked} >= %s)
                ORDER BY symbol
            """, (*args, as_of, asset, after, cutoff, cutoff))
            for symbol, payload in records:
                remaining -= len(payload.encode()) + len(symbol) + 4
                if remaining < 0:
                    if not items:
                        raise ValueError("Oversized screener record.")
                    cursor = next(reversed(items))
                    break
                patch_data = json.loads(payload)
                items[symbol] = clean_details(asset, symbol, patch_data) if kind == "details" else patch_data
        result = dict(asset=asset, as_of=as_of.isoformat(), version=current, items=items, next=cursor)
        if projection:
            result.update(fields=projection.fields, previous=projection.previous)
        if series:
            result["series"] = True
        return result
