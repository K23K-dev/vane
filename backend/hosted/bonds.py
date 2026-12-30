"""Immutable bond reports. Only the scheduled publisher contacts providers."""
from __future__ import annotations

import gzip
import io
import json
import logging
import threading
import time
from datetime import date, datetime, timedelta

import httpx
from fastapi import HTTPException

from backend.hosted import snapshots
from backend.market.sessions import EASTERN

log = logging.getLogger(__name__)
_SECTIONS = {None: "bonds/treasury", "LQD": "bonds/lqd", "HYG": "bonds/hyg"}
_locks = {fund: threading.Lock() for fund in _SECTIONS}
_memory: dict[str | None, tuple[float, dict]] = {}
_LIMIT = 4_000_000


def _validate(fund: str | None, report: dict, today: date) -> date:
    stamp = date.fromisoformat(report["as_of"])
    rows = report["rows"]
    # Check scope and provenance on both sides of storage. Local-only workbooks
    # and dealer survey data do not belong in a public snapshot.
    source = "sec-nport" if fund else "fiscal-data"
    if (report["asset"] != "bond" or report.get("scope") != fund or report["source"] != source
            or stamp > today or not rows or len(rows) > report["universe_size"]
            or len({r["symbol"] for r in rows}) != len(rows)):
        raise ValueError("Invalid bond report")
    for row in rows:
        metrics = row["metrics"]
        if (not row["symbol"] or not row["name"] or row["price"] is not None
                or date.fromisoformat(metrics["B015"]) <= stamp or "B913" in metrics):
            raise ValueError("Invalid bond terms")
        if fund and (metrics["B931"] != fund or metrics["B920"] != report["as_of"]):
            raise ValueError("Mismatched fund or reporting date")
    return stamp


def _latest(fund: str | None, today: date) -> dict | None:
    section = _SECTIONS[fund]
    for path in snapshots._blobs.list(section, 3):
        try:
            raw = snapshots._blobs.get(path)
            if not raw or len(raw) > _LIMIT:
                continue
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                body = stream.read(_LIMIT + 1)
            if len(body) > _LIMIT:
                continue
            report = json.loads(body)
            stamp = _validate(fund, report, today)
            if snapshots._key(section, stamp) == path:
                return report
        except Exception as exc:
            # A bad file must not hide the previous two good publications.
            log.warning("Skipping %s report (%s)", section, type(exc).__name__)
    return None


def read_bonds(fund: str | None) -> dict:
    today = datetime.now(EASTERN).date()
    with _locks[fund]:
        cached = _memory.get(fund)
        failed = False
        if cached and cached[0] > time.monotonic():
            report = cached[1]
        else:
            try:
                report = _latest(fund, today)
            except Exception as exc:
                log.warning("Bond storage unavailable (%s)", type(exc).__name__)
                report = None
            if report is not None:
                _memory[fund] = (time.monotonic() + 300, report)
            elif cached:
                report, failed = cached[1], True
            else:
                raise HTTPException(503, "Published bond data is temporarily unavailable.")
    # SEC disclosures have a reporting lag. Never label them as today's quotes.
    age = today - date.fromisoformat(report["as_of"])
    return {**report, "stale": failed or age > timedelta(days=155 if fund else 4)}


def publish(fund: str | None, report: dict, today: date) -> str:
    """Never roll back a report if an older filing is returned on a retry."""
    stamp = _validate(fund, report, today)
    section = _SECTIONS[fund]
    previous = _latest(fund, today)
    if previous and previous["as_of"] >= report["as_of"]:
        return "unchanged"
    body = json.dumps(report, separators=(",", ":"), allow_nan=False).encode()
    if len(body) > _LIMIT:
        raise ValueError("Oversized bond report")
    snapshots._blobs.put(snapshots._key(section, stamp), gzip.compress(body, compresslevel=5))
    with _locks[fund]:
        _memory.pop(fund, None)
    snapshots._prune(section)
    return "published"


def _load(fund: str | None, now: datetime) -> dict:
    if fund:
        from backend.screener.hosted_corporates import corporate_snapshot
        return corporate_snapshot(fund, now)
    from backend.screener.hosted_treasuries import treasury_snapshot
    return treasury_snapshot(now)


def refresh_bonds() -> dict:
    now = datetime.now(EASTERN)
    sections = {}
    # Fetch funds serially to respect EDGAR request pacing. An unavailable
    # source does not block the other two or replace its last good file.
    for fund in _SECTIONS:
        name = fund or "treasury"
        try:
            report = _load(fund, now)
            sections[name] = publish(fund, report, now.date())
        except Exception as exc:
            reason = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                reason = f"HTTP {exc.response.status_code} at {exc.request.url.path}"
            log.warning("Bond refresh failed for %s (%s)", name, reason)
            sections[name] = "failed"
    status = "partial" if "failed" in sections.values() else "complete"
    return {"status": status, "sections": sections}
