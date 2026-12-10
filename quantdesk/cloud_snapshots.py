"""Private Vercel Blob snapshots of the shared, read-only dashboard feeds."""

from __future__ import annotations

import gzip
import io
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from datetime import UTC, date, datetime, time as day_time, timedelta
from itertools import islice
from zoneinfo import ZoneInfo

from quantdesk.calendar_api import RELEASE_PAGES, EconomicCalendar, economic_calendar
from quantdesk.earnings_api import EarningsCalendar, earnings_calendar
from quantdesk.market import MarketSnapshot
from quantdesk.market_api import market_service
from quantdesk.models import DiscoverResponse
from quantdesk.settings import Settings


EASTERN = ZoneInfo("America/New_York")
MODELS = {"market": MarketSnapshot, "earnings": EarningsCalendar, "calendar": EconomicCalendar, "discover": DiscoverResponse}
PREFIX = "disclosed-dashboard/v1"
MAX_BYTES = 12 * 1024 * 1024
REFRESH_SECONDS = 225
_memory: dict[str, tuple[float, date, tuple[date, dict] | None]] = {}
_locks = {name: threading.Lock() for name in MODELS}
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hosted-feed")
_batch_lock = threading.Lock()
_running: dict[str, Future] = {}


def _configured() -> bool:
    return any(os.environ.get(key) for key in ("BLOB_STORE_ID", "BLOB_READ_WRITE_TOKEN", "VERCEL_BLOB_READ_WRITE_TOKEN"))


def _key(section: str, day: date) -> str:
    # Blob list() orders paths lexicographically. Reverse dates put the latest
    # successful day first, including after a gap in scheduled runs.
    return f"{PREFIX}/{section}/{date.max.toordinal() - day.toordinal():07}.json.gz"


def _previous_weekday(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _slot(now: datetime) -> date:
    utc = now.astimezone(UTC)
    return utc.date() if utc.weekday() < 5 and utc.hour >= 23 else _previous_weekday(utc.date())


class _PrivateBlobs:
    def get(self, path: str) -> bytes | None:
        from vercel.blob import BlobNotFoundError
        from vercel.blob.sync import get_blob
        try:
            return get_blob(path, access="private").body
        except BlobNotFoundError:
            return None

    def put(self, path: str, body: bytes) -> None:
        from vercel.blob.sync import put_blob
        # Immutable names also prevent a delayed invocation overwriting a newer run.
        put_blob(path, body, access="private", add_random_suffix=False, allow_overwrite=False,
                 content_type="application/gzip", cache_control_max_age=86400)

    def list(self, section: str, limit: int) -> list[str]:
        from vercel.blob.sync import query_blobs
        return [entry.pathname for entry in islice(query_blobs(prefix=f"{PREFIX}/{section}/", page_size=limit), limit)]

    def delete(self, paths: list[str]) -> None:
        from vercel.blob.sync import delete_blob
        delete_blob(paths)


_blobs = _PrivateBlobs()


def _decode(section: str, raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized snapshot")
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
        body = compressed.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("Oversized snapshot")
    return MODELS[section].model_validate_json(body).model_dump(mode="json")


def _load(section: str, today: date) -> tuple[date, dict] | None:
    # Most warm requests use memory; most cold requests need just one cheap
    # private GET. Only a missed publication needs the more expensive list API.
    tried = set()
    for day in (today, _previous_weekday(today)):
        path = _key(section, day)
        tried.add(path)
        raw = _blobs.get(path)
        if raw is not None:
            return day, _decode(section, raw)
    for path in _blobs.list(section, 3):
        if path in tried:
            continue
        day = date.fromordinal(date.max.toordinal() - int(path.rsplit("/", 1)[1].split(".")[0]))
        if path != _key(section, day) or day > today:
            continue
        raw = _blobs.get(path)
        if raw is not None:
            return day, _decode(section, raw)
    return None


def read_snapshot(section: str, *, side: str = "both", limit: int = 20) -> dict | None:
    if section not in MODELS or not _configured() or side not in {"both", "purchase", "sale"} or not 1 <= limit <= 50:
        return None
    now = datetime.now(EASTERN)
    today = now.date()
    slot = _slot(now)
    with _locks[section]:
        cached = _memory.get(section)
        if cached and cached[0] > time.monotonic() and cached[1] == slot:
            found = cached[2]
        else:
            try:
                found = _load(section, slot)
            except Exception:
                # Storage is optional. A warmed instance can still serve its last
                # copy during an outage; a cold one can fall back to live providers.
                found = cached[2] if cached else None
            _memory[section] = (time.monotonic() + (300 if found else 30), slot, found)
    if not found:
        return None
    saved, body = found
    data = dict(body)
    if saved < slot:
        data["warnings"] = [*data["warnings"], f"Showing the dashboard snapshot from {saved.isoformat()}."]
    if section in {"calendar", "earnings"}:
        if section == "earnings" and data["end_date"] < today.isoformat():
            return None
        events = []
        for event in data["events"]:
            if event["date"] < today.isoformat():
                continue
            if event["date"] == today.isoformat():
                if section == "calendar" and event.get("time_et") and event["time_et"] < now.strftime("%H:%M"):
                    continue
                if section == "earnings" and event.get("session") == "Before open" and now.time() >= day_time(9, 30):
                    continue
            events.append(event)
        data["events"] = events
    if section == "discover":
        items = [item for item in data["items"] if side == "both" or item["side"] == side]
        # A truncated 50-item snapshot cannot prove what would follow a short
        # side-specific prefix. Let the normal filtered route handle that case.
        if side != "both" and data["items_truncated"] and len(items) < limit:
            return None
        data.update(side=side, items=items[:limit], items_truncated=data["items_truncated"] or len(items) > limit)
    return data


def _fetch(section: str, service):
    if section == "market":
        return market_service().snapshot()
    if section == "earnings":
        return earnings_calendar(wait=True)
    if section == "calendar":
        return economic_calendar()
    if service is not None:
        return service.discover(side="both", limit=50)
    from quantdesk.app import build_service
    service, client = build_service(Settings.from_env())
    try:
        return service.discover(side="both", limit=50)
    finally:
        client.close()


def _calendar_snapshot(current: EconomicCalendar, previous: dict | None, now: datetime) -> EconomicCalendar | None:
    groups = {"BLS": set(RELEASE_PAGES), "Federal Reserve": {"FOMC policy decision"}}
    # Older saved responses only carried the earliest source date and warnings.
    failed = set(current.unavailable_sources)
    for group in groups:
        if any(w.startswith(group + " calendar") and "unavailable" in w.lower() for w in current.warnings):
            failed.add(group)
    prior = EconomicCalendar.model_validate(previous) if previous else None
    observed = {}
    events = []
    succeeded = False
    # Replace any local cache-date suffix with the date of the actual chosen rows.
    warnings = [w.split(". Showing the schedule saved on ")[0] + "." if ". Showing the schedule saved on " in w else w
                for w in current.warnings]
    local = now.astimezone(EASTERN)
    for group, titles in groups.items():
        rows = [e for e in current.events if e.title in titles]
        stamp = current.source_fetched_at.get(group) or (current.fetched_at if rows else None)
        old_rows = [e for e in prior.events if e.title in titles] if prior else []
        old_stamp = prior.source_fetched_at.get(group) if prior else None
        if not old_stamp and old_rows:
            old_stamp = prior.fetched_at
        if group in failed:
            if not any(group + " calendar" in note and "unavailable" in note for note in warnings):
                warnings.append(f"{group} calendar unavailable.")
            if old_stamp and (not stamp or old_stamp >= stamp):
                rows, stamp = old_rows, old_stamp
        elif stamp:
            # A successful retrieval may legitimately remove a release or leave
            # no upcoming dates. Only the current schedule is authoritative.
            if old_stamp and stamp < old_stamp:
                return None
            succeeded = True
        rows = [e for e in rows if e.date > local.date() or
                (e.date == local.date() and (not e.time_et or e.time_et >= local.strftime("%H:%M")))]
        if stamp and (rows or group not in failed):
            observed[group] = stamp
        if rows and group in failed and stamp:
            label = "CPI and jobs release dates" if group == "BLS" else "FOMC dates"
            warnings.append(f"Showing {label} from the schedule verified on {stamp.astimezone(EASTERN):%Y-%m-%d}.")
        events.extend(rows)
    if not succeeded or not events:
        return None
    return EconomicCalendar(events=sorted(events, key=lambda e: (e.date, e.time_et or "", e.title)),
                            fetched_at=min(observed.values()), source_fetched_at=observed,
                            unavailable_sources=sorted(failed), warnings=warnings)


def _usable(section: str, data: dict, previous: dict | None) -> bool:
    if section == "calendar":
        # _calendar_snapshot checked the two source timestamps individually.
        return bool(data["events"])
    stamp = "as_of" if section == "market" else "fetched_at"
    if previous and datetime.fromisoformat(data[stamp]) < datetime.fromisoformat(previous[stamp]):
        return False
    if section == "market":
        impaired = any("unavailable" in warning.lower() or "older session" in warning.lower() for warning in data["warnings"])
        if impaired or not data["indicators"] or not data["sectors"]:
            return False
        for group, key, value in (("indicators", "id", "value"), ("sectors", "ticker", "day_pct")):
            dates = {row[key]: row["as_of"] for row in data[group] if row[value] is not None and row["as_of"]}
            if len(dates) != len(data[group]) or any(row["as_of"] and dates.get(row[key], "") < row["as_of"]
                                                    for row in (previous or {}).get(group, [])):
                return False
        return True
    if section == "discover":
        prefix_ok = data["latest_prefix_complete"] and data["stop_reason"] in {"feed_exhausted", "limit_satisfied"}
        bounded = data["stop_reason"] == "safety_limit" and bool(data["items"]) and not data["filings_failed"]
        if previous and previous["official_filing_date"] == data["official_filing_date"] and previous["latest_prefix_complete"]:
            bounded = False
        return (prefix_ok or bounded) and (data["official_filing_date"] or "") >= ((previous or {}).get("official_filing_date") or "")
    impaired = any("unavailable" in warning.lower() or "could not verify" in warning.lower() for warning in data["warnings"])
    return not data["refreshing"] and not impaired and data["end_date"] >= (previous or {}).get("end_date", "")


def _capture(section: str, service, today: date, deadline: float) -> str:
    previous = _load(section, today)
    if previous and previous[0] == today:
        return "already_saved"
    result = MODELS[section].model_validate(_fetch(section, service))
    if section == "calendar":
        result = _calendar_snapshot(result, previous[1] if previous else None, datetime.now(UTC))
        if result is None:
            return "upstream_partial"
    data = result.model_dump(mode="json")
    if not _usable(section, data, previous[1] if previous else None):
        return "upstream_partial"
    body = result.model_dump_json().encode()
    if len(body) > MAX_BYTES:
        return "too_large"
    if time.monotonic() >= deadline:
        return "timeout"
    path = _key(section, today)
    try:
        _blobs.put(path, gzip.compress(body, compresslevel=5))
    except Exception:
        # A simultaneous invocation may already have created the same immutable day.
        if _blobs.get(path) is not None:
            return "already_saved"
        raise
    with _locks[section]:
        _memory[section] = (time.monotonic() + 300, today, (today, data))
    old = _blobs.list(section, 8)[3:]
    if old:
        _blobs.delete(old)
    return "saved"


def refresh_snapshots(service=None) -> dict:
    if not _configured():
        return {"status": "unconfigured", "sections": {}}
    with _batch_lock:
        if any(not job.done() for job in _running.values()):
            return {"status": "busy", "sections": {}}
        deadline = time.monotonic() + REFRESH_SECONDS
        today = _slot(datetime.now(UTC))
        _running.clear()
        # Preserve Vercel's request-scoped OIDC credentials in the workers.
        _running.update({name: _pool.submit(copy_context().run, _capture, name, service, today, deadline)
                         for name in MODELS})
        jobs = dict(_running)
    completed, _ = wait(jobs.values(), timeout=max(0, deadline - time.monotonic()))
    sections = {}
    for name, job in jobs.items():
        try:
            sections[name] = job.result() if job in completed else "timeout"
        except Exception:
            # Internal provider errors may contain credentials or request headers.
            sections[name] = "unavailable"
    good = all(value in {"already_saved", "saved"} for value in sections.values())
    return {"status": "complete" if good else "partial", "sections": sections}
