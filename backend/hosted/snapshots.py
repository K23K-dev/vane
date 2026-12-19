"""Private Vercel Blob snapshots of the shared, read-only dashboard feeds."""

from __future__ import annotations

import gzip
import io
import logging
import os
import threading
import time
import zlib
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from datetime import UTC, date, datetime, timedelta
from itertools import islice

from backend.calendars.backup import supplement_bls
from backend.calendars.earnings import EarningsCalendar, earnings_calendar
from backend.calendars.economic import (
    CALENDAR_GROUPS,
    EASTERN,
    CalendarEvent,
    EconomicCalendar,
    economic_calendar,
)
from backend.feed_http import calendar_client
from backend.market.api import MarketSummary, market_service, market_summary
from backend.market.indicators import (
    FEAR_GREED,
    FORWARD_PE,
    MONTHLY_MAX_AGE,
    OPTIONAL_INDICATORS,
    OPTIONAL_WARNINGS,
    SPX,
    MarketIndicator,
    MarketSnapshot,
    _indicator,
    _latest_close_check,
    is_current_sentiment,
    supplement_spx,
)


class _Chart(MarketSnapshot):
    # The publication day may differ from the last trading day.
    slot: date


MODELS = {"market": MarketSnapshot, "earnings": EarningsCalendar, "calendar": EconomicCalendar}
# Fixed views of a single successful publication, never additional scheduled jobs.
CHARTS = ("spy", "qqq", "spx")
_MARKET_VIEWS = {"summary": MarketSummary, **dict.fromkeys(CHARTS, _Chart)}
_READ_MODELS = {**MODELS, **_MARKET_VIEWS, "settlement": MarketSnapshot, "crypto": MarketSnapshot}
PREFIX = "disclosed-dashboard"
MAX_BYTES = 12 * 1024 * 1024
REFRESH_SECONDS = 225
# Cache validated models so publication checks never have to serialize histories.
SnapshotBody = MarketSnapshot | EarningsCalendar | EconomicCalendar
SavedSnapshot = tuple[date, SnapshotBody]
_memory: dict[str, tuple[float, date, SavedSnapshot | None]] = {}
_locks = {name: threading.Lock() for name in _READ_MODELS}
_pool = ThreadPoolExecutor(max_workers=len(MODELS) + 1, thread_name_prefix="hosted-feed")
_batch_lock = threading.Lock()
_running: dict[str, Future] = {}
log = logging.getLogger(__name__)

# One worker shares a repair across summary, chart and full-history requests.
_repair_lock = threading.Lock()
_repair: tuple[datetime, date, datetime, MarketSnapshot] | None = None


def _configured() -> bool:
    return any(os.environ.get(key) for key in ("BLOB_STORE_ID", "BLOB_READ_WRITE_TOKEN", "VERCEL_BLOB_READ_WRITE_TOKEN"))


def _prefix(section: str) -> str:
    # Daily blobs are immutable. Market v3 predates SPX history.
    if section in CHARTS:
        return f"{_prefix('charts')}{section}/"
    # Only the summary needs a new version for the longer SPX preview.
    version = {"market": "v4", "charts": "v4", "summary": "v5"}.get(section, "v1")
    return f"{PREFIX}/{version}/{section}/"


def _key(section: str, day: date) -> str:
    # Blob list() orders paths lexicographically. Reverse dates put the latest
    # successful day first, including after a gap in scheduled runs.
    return f"{_prefix(section)}{date.max.toordinal() - day.toordinal():07}.json.gz"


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
        return [entry.pathname for entry in islice(query_blobs(prefix=_prefix(section), page_size=limit), limit)]

    def delete(self, paths: list[str]) -> None:
        from vercel.blob.sync import delete_blob
        delete_blob(paths)


_blobs = _PrivateBlobs()


def _decode(section: str, raw: bytes) -> SnapshotBody:
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized snapshot")
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
        body = compressed.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("Oversized snapshot")
    return _READ_MODELS[section].model_validate_json(body)


def _read_valid(section: str, path: str) -> SnapshotBody | None:
    raw = _blobs.get(path)
    if raw is None:
        return None
    try:
        return _decode(section, raw)
    except (ValueError, gzip.BadGzipFile, EOFError, zlib.error) as exc:
        # One corrupt or obsolete object must not hide older verified copies.
        log.warning("Skipping invalid %s snapshot (%s)", section, type(exc).__name__)
        return None


def _market_view(section: str, today: date, snapshot: MarketSnapshot) -> MarketSnapshot | None:
    if section == "summary":
        return market_summary(snapshot)
    series = next((s for s in snapshot.indicators if s.id == section), None)
    if not series or not series.history:
        return None
    return _Chart(slot=today, as_of=snapshot.as_of, indicators=[series], sectors=[], warnings=snapshot.warnings)


def _valid_chart(section: str, today: date, data: SnapshotBody) -> bool:
    if not isinstance(data, _Chart) or data.slot != today or len(data.indicators) != 1:
        return False
    series = data.indicators[0]
    if series.id != section or not series.history:
        return False
    last = series.history[-1]
    if last.date != series.as_of or last.value != series.value:
        return False
    # Compare against the overview if this worker already has it. A direct
    # chart request should never have to download a second file to do so.
    cached = _memory.get("summary")
    if cached and cached[2] and cached[2][0] == today:
        summary = cached[2][1]
        return isinstance(summary, MarketSummary) and data.as_of == summary.as_of and any(
            s.id == section and s.as_of == series.as_of and s.value == series.value for s in summary.indicators
        )
    return True


def _load(section: str, today: date) -> SavedSnapshot | None:
    if section in _MARKET_VIEWS:
        # Older views must never be selected independently. Fall through to
        # the full market loader for older publications and their warnings.
        cached = _memory.get("market")
        if cached and cached[1] == today:
            retry_at, _, saved = cached
            if saved and saved[0] == today and isinstance(saved[1], MarketSnapshot):
                view = _market_view(section, today, saved[1])
                return (today, view) if view is not None else None
            if retry_at > time.monotonic():
                return None
        view = _read_valid(section, _key(section, today))
        return (today, view) if view is not None else None
    # Most warm requests use memory; most cold requests need just one cheap
    # private GET. Only a missed publication needs the more expensive list API.
    tried = set()
    for day in (today, _previous_weekday(today)):
        path = _key(section, day)
        tried.add(path)
        data = _read_valid(section, path)
        if data is not None:
            return day, data
    for path in _blobs.list(section, 3):
        if path in tried:
            continue
        day = date.fromordinal(date.max.toordinal() - int(path.rsplit("/", 1)[1].split(".")[0]))
        if path != _key(section, day) or day > today:
            continue
        data = _read_valid(section, path)
        if data is not None:
            return day, data
    return None


def read_snapshot(section: str) -> SnapshotBody | None:
    """Return a request-specific view of the validated feed, ready for FastAPI."""
    if section not in _READ_MODELS or not _configured():
        return None
    now = datetime.now(EASTERN)
    slot = _slot(now)
    with _locks[section]:
        cached = _memory.get(section)
        # A completed daily market blob cannot change. Keep checking for a
        # missing publication when we've only found an older day (or nothing).
        immutable = section == "market" or section in _MARKET_VIEWS
        complete = immutable and cached and cached[2] and cached[2][0] == slot
        if cached and cached[1] == slot and (complete or cached[0] > time.monotonic()):
            found = cached[2]
        else:
            try:
                found = _load(section, slot)
            except Exception:
                # Storage is optional. A warmed instance can still serve its last
                # copy during an outage; a cold one can fall back to live providers.
                found = cached[2] if cached and section not in _MARKET_VIEWS else None
            _memory[section] = (time.monotonic() + (300 if found else 30), slot, found)
    if not found:
        return None
    saved, body = found
    if section in CHARTS and not _valid_chart(section, slot, body):
        return None
    warnings = body.warnings.copy()
    if saved < slot:
        warnings.append(f"Showing the dashboard snapshot from {saved.isoformat()}.")
    if isinstance(body, MarketSnapshot):
        # The histories are read-only. Copy the top-level lists so request
        # warnings and summary projections never alter the shared snapshot.
        update = {
            "indicators": body.indicators.copy(), "sectors": body.sectors.copy(),
            "warnings": warnings,
        }
        if isinstance(body, MarketSummary):
            update.update(partial_history=body.partial_history.copy(), prior_highs=body.prior_highs.copy())
        return body.model_copy(update=update)
    if isinstance(body, EarningsCalendar):
        if body.end_date < now.date():
            return None
        visible = body.visible(now, refreshing=body.refreshing)
        visible.warnings = warnings
        return visible
    events = [event for event in body.events if event.is_upcoming(now)]
    return body.model_copy(update={"events": events, "warnings": warnings})


def _fetch(section: str):
    if section == "market":
        return market_service().snapshot()
    if section == "earnings":
        return earnings_calendar(wait=True)
    if section == "calendar":
        current = economic_calendar()
        return supplement_bls(current, datetime.now(UTC), calendar_client.get())
    raise ValueError(f"Unknown snapshot section: {section}")


def _calendar_snapshot(
    current: EconomicCalendar, prior: EconomicCalendar | None, now: datetime,
) -> EconomicCalendar | None:
    # Older saved responses only carried the earliest source date and warnings.
    failed = set(current.unavailable_sources)
    observed = {}
    release_stamps = {}
    missing = set(current.unavailable_releases)
    events = []
    succeeded = False
    # Replace any local cache-date suffix with the date of the actual chosen rows.
    warnings = [w.split(". Showing the schedule saved on ")[0] + "." if ". Showing the schedule saved on " in w else w
                for w in current.warnings if not (w.startswith("Showing the ") and " schedule saved on " in w)]
    local = now.astimezone(EASTERN)
    for group, titles in CALENDAR_GROUPS.items():
        if any(w.startswith(group + " calendar") and "unavailable" in w.lower() for w in current.warnings):
            failed.add(group)
        if group in failed:
            if not missing.intersection(titles):
                missing.update(titles)  # Legacy snapshots only identified the provider.
            if not any(group + " calendar" in note and "unavailable" in note for note in warnings):
                warnings.append(f"{group} calendar unavailable.")
        for title in sorted(titles):
            rows, stamp = current.release(group, title)
            old_rows, old_stamp = prior.release(group, title) if prior else ([], None)
            rows = [event for event in rows if event.is_upcoming(local)]
            old_rows = [event for event in old_rows if event.is_upcoming(local)]
            # A timestamp alone doesn't verify future coverage. This also
            # handles older snapshots captured just after a release.
            if old_rows and (not rows or (stamp and old_stamp and stamp < old_stamp)):
                failed.add(group)
                missing.add(title)
            if title in missing:
                if old_rows and old_stamp and (not rows or not stamp or old_stamp >= stamp):
                    rows, stamp = old_rows, old_stamp
            elif stamp:
                succeeded = True
            if stamp and (rows or title not in missing):
                observed[group] = min(stamp, observed.get(group, stamp))
                release_stamps[title] = stamp
            if rows and title in missing and stamp:
                warnings.append(f"Showing {title} from the schedule verified on {stamp.astimezone(EASTERN):%Y-%m-%d}.")
            events.extend(rows)
    if not succeeded or not events:
        return None
    return EconomicCalendar(events=sorted(events, key=CalendarEvent.sort_key),
                            fetched_at=min(observed.values()), source_fetched_at=observed,
                            release_fetched_at=release_stamps, unavailable_releases=sorted(missing),
                            unavailable_sources=sorted(failed), warnings=warnings)


def _preserve_history(fresh: MarketIndicator, saved: MarketIndicator) -> MarketIndicator | None:
    """Keep earlier history when a cold worker receives only a short update."""
    if fresh.id == FORWARD_PE.id:
        values = {p.date: p.value for p in saved.history}
        values.update((p.date, p.value) for p in fresh.history)
        if len(values) > len(fresh.history):
            return _indicator(FORWARD_PE, sorted(values.items())).model_copy(
                update={"attribution": fresh.attribution})
        return fresh
    if fresh.id == SPX.id:
        fresh = supplement_spx(fresh, saved)
    if fresh.history and saved.history and saved.history[0].date < fresh.history[0].date:
        # A stock split can change the scale. Join only at an identical close.
        first = fresh.history[0]
        overlap = next((i for i, p in enumerate(saved.history)
                        if p.date == first.date and p.value == first.value), None)
        if overlap is None:
            return None
        return fresh.model_copy(update={"history": saved.history[:overlap] + fresh.history})
    return fresh


def _with_saved_indicators(current: MarketSnapshot, previous: MarketSnapshot, today: date) -> MarketSnapshot:
    # A daily publication must not give an older observation a fresh lifetime.
    indicators = current.indicators.copy()
    warnings = current.warnings.copy()
    for saved in previous.indicators:
        info = OPTIONAL_INDICATORS.get(saved.id)
        if info is None:
            continue
        if saved.value is None or saved.as_of is None:
            continue
        if info == FEAR_GREED:
            if not 0 <= saved.value <= 100 or not is_current_sentiment(saved.as_of, today):
                continue
        elif info in (SPX, FORWARD_PE):
            if saved.value <= 0 or not today - timedelta(days=7) <= saved.as_of <= today:
                continue
        elif saved.value <= 0 or not today - MONTHLY_MAX_AGE <= saved.as_of <= today:
            continue
        index = next((i for i, row in enumerate(indicators) if row.id == info.id), None)
        if index is None:
            indicators.append(saved)
        else:
            fresh = indicators[index]
            if fresh.value is not None and fresh.as_of and fresh.as_of >= saved.as_of:
                if info in (SPX, FORWARD_PE):
                    indicators[index] = _preserve_history(fresh, saved) or fresh
                continue
            indicators[index] = saved
        warnings.append(f"{info.label}: showing the saved reading from {saved.as_of}.")
    return current.model_copy(update={"indicators": indicators, "warnings": warnings})


def _market_usable(current: MarketSnapshot, previous: MarketSnapshot | None) -> bool:
    if previous and current.as_of < previous.as_of:
        return False
    if any("unavailable" in w.lower() or "older session" in w.lower()
           for w in current.warnings if not w.startswith(OPTIONAL_WARNINGS)):
        return False
    required = [row for row in current.indicators if row.id not in OPTIONAL_INDICATORS]
    indicators = {row.id: row.as_of for row in required if row.value is not None and row.as_of}
    sectors = {row.ticker: row.as_of for row in current.sectors if row.day_pct is not None and row.as_of}
    # A missing reading or duplicate key must not replace a verified snapshot.
    if not indicators or len(indicators) != len(required):
        return False
    if not sectors or len(sectors) != len(current.sectors):
        return False
    if not previous:
        return True
    prior_required = (row for row in previous.indicators if row.id not in OPTIONAL_INDICATORS and row.as_of)
    if any(row.id not in indicators or indicators[row.id] < row.as_of for row in prior_required):
        return False
    return all(row.ticker in sectors and sectors[row.ticker] >= row.as_of
               for row in previous.sectors if row.as_of)


def _earnings_usable(current: EarningsCalendar, previous: EarningsCalendar | None) -> bool:
    if previous and (current.fetched_at < previous.fetched_at or current.end_date < previous.end_date):
        return False
    return not current.refreshing and not any(
        "unavailable" in warning.lower() or "could not verify" in warning.lower() for warning in current.warnings
    )


def _pending(market: MarketSnapshot, day: date) -> set[str]:
    # Monthly data has its own release calendar. EFFR is published in arrears.
    pending = set()
    for series in market.indicators:
        if series.id in {"cape", "margin_debt"}:
            continue
        due = _previous_weekday(day) if series.id == "effr" else day
        if not series.as_of or series.as_of < due:
            pending.add(series.id)
    if any(not s.as_of or s.as_of < day for s in market.sectors):
        pending.add("sector_breadth")
    return pending


def _update_closes(saved: MarketSnapshot, now: datetime, day: date) -> MarketSnapshot:
    pending = _pending(saved, day)
    if not pending:
        return saved
    fresh = market_service().snapshot(only=pending, now=now)
    previous = {s.id: s for s in saved.indicators}
    updates = {}
    for series in fresh.indicators:
        old = previous.get(series.id)
        if (not old or not series.as_of or series.as_of > day or series.value is None
                or (old.as_of and series.as_of <= old.as_of) or not series.history):
            continue
        merged = _preserve_history(series, old)
        if merged is not None:
            updates[series.id] = merged
    sectors = {s.ticker: s for s in fresh.sectors if s.day_pct is not None and s.as_of == day}
    advanced = [sectors.get(s.ticker, s) if not s.as_of or s.as_of < day else s for s in saved.sectors]
    if not updates and advanced == saved.sectors:
        return saved
    resolved = tuple(previous[key].label + ": " for key in updates)
    return MarketSnapshot(
        as_of=now, indicators=[updates.get(s.id, s) for s in saved.indicators], sectors=advanced,
        warnings=[w for w in saved.warnings if not w.startswith(resolved)],
    )


def current_market(saved: MarketSnapshot) -> MarketSnapshot:
    """Skip all IO for current views. Repair a late feed even before the evening job."""
    global _repair
    now = datetime.now(UTC)
    day = _latest_close_check(now).date()
    if not _pending(saved, day) or not _configured():
        return saved
    with _repair_lock:
        cached = _repair
        full = saved
        if cached and cached[:2] == (saved.as_of, day):
            if cached[3].as_of <= now < cached[2]:
                return cached[3]
            full = cached[3]
        try:
            if _slot(now) == day and _pending(full, day):
                settled = _read_valid("settlement", _key("settlement", day))
                if isinstance(settled, MarketSnapshot) and _market_usable(settled, full):
                    full = settled
        except Exception as exc:
            log.warning("Settlement read failed (%s)", type(exc).__name__)
        if isinstance(full, (MarketSummary, _Chart)):
            full = read_snapshot("market")
            if not isinstance(full, MarketSnapshot):
                return saved
        try:
            full = _update_closes(full, now, day)
        except Exception as exc:
            log.warning("Close check failed (%s)", type(exc).__name__)
        ttl = timedelta(minutes=5) if _pending(full, day) else timedelta(days=1)
        _repair = (saved.as_of, day, now + ttl, full)
        return full


def _prune(section: str) -> None:
    if section == "charts":
        # One listing and at most one batched delete for all three charts.
        paths = _blobs.list(section, 8 * len(CHARTS))
        old = []
        for ticker in CHARTS:
            old.extend([path for path in paths if path.startswith(_prefix(ticker))][3:])
    else:
        old = _blobs.list(section, 8)[3:]
    if old:
        _blobs.delete(old)


def _save_views(market: MarketSnapshot, today: date, deadline: float) -> None:
    for section in _MARKET_VIEWS:
        if time.monotonic() >= deadline:
            return
        try:
            view = _market_view(section, today, market)
            if view is None or (section in CHARTS and not _valid_chart(section, today, view)):
                continue
            body = view.model_dump_json().encode()
            _blobs.put(_key(section, today), gzip.compress(body, compresslevel=5))
        except Exception as exc:
            log.warning("Could not save %s (%s)", section, type(exc).__name__)
    for section in ("summary", "charts"):
        if time.monotonic() >= deadline:
            return
        try:
            _prune(section)
        except Exception as exc:
            log.warning("Could not prune %s (%s)", section, type(exc).__name__)


def _capture(section: str, today: date, deadline: float, settle: bool = False) -> str:
    saved = _load(section, today)
    previous = saved[1] if saved else None
    if saved and saved[0] == today:
        if not settle or section != "market":
            return "already_saved"
        # The second job can extend the evening snapshot, never overwrite it.
        now = datetime.now(UTC)
        day = _latest_close_check(now).date()
        if day != today or not _pending(previous, day):
            return "already_saved"
        section = "settlement"
        if _read_valid(section, _key(section, today)) is not None:
            return "already_saved"
        result = _update_closes(previous, now, day)
        if result is previous or not _market_usable(result, previous):
            return "upstream_partial"
    else:
        result = MODELS[section].model_validate(_fetch(section))
    if section == "market":
        if previous:
            result = _with_saved_indicators(result, previous, datetime.now(EASTERN).date())
        if not _market_usable(result, previous):
            return "upstream_partial"
    elif section == "calendar":
        result = _calendar_snapshot(result, previous, datetime.now(UTC))
        if result is None:
            return "upstream_partial"
    elif section == "earnings" and not _earnings_usable(result, previous):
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
        if _read_valid(section, path) is not None:
            return "already_saved"
        raise
    with _locks[section]:
        _memory[section] = (time.monotonic() + 300, today, (today, result))
    _prune(section)
    if section == "market" and time.monotonic() < deadline:
        # Only the winner of the immutable full write may publish derived views.
        _save_views(result, today, deadline)
    return "saved"


def refresh_snapshots(*, settle: bool = False) -> dict:
    if not _configured():
        return {"status": "unconfigured", "sections": {}}
    with _batch_lock:
        if any(not job.done() for job in _running.values()):
            return {"status": "busy", "sections": {}}
        deadline = time.monotonic() + REFRESH_SECONDS
        now = datetime.now(UTC)
        today = _slot(now)
        _running.clear()
        # Preserve Vercel's request-scoped OIDC credentials in the workers.
        if not settle or now.weekday() in range(1, 6):
            _running.update({name: _pool.submit(copy_context().run, _capture, name, today, deadline, settle)
                             for name in MODELS})
        if settle:
            from backend.hosted.crypto import refresh_crypto
            _running["crypto"] = _pool.submit(copy_context().run, refresh_crypto)
        jobs = dict(_running)
    completed, _ = wait(jobs.values(), timeout=max(0, deadline - time.monotonic()))
    sections = {}
    for name, job in jobs.items():
        try:
            sections[name] = job.result() if job in completed else "timeout"
        except Exception as exc:
            # Internal provider errors may contain credentials or request headers.
            log.warning("Refresh failed for %s (%s)", name, type(exc).__name__)
            sections[name] = "unavailable"
    good = all(value in {"already_saved", "saved"} for value in sections.values())
    return {"status": "complete" if good else "partial", "sections": sections}
