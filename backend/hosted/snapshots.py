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
from typing import NamedTuple

from starlette.background import BackgroundTasks

from backend.calendars.backup import supplement_bls
from backend.calendars.earnings import EarningsCalendar, earnings_calendar
from backend.calendars.economic import (
    CALENDAR_GROUPS,
    CalendarEvent,
    EconomicCalendar,
    economic_calendar,
)
from backend.feed_http import calendar_client
from backend.health import pending_closes
from backend.market.api import (
    CHART_PREVIEWS,
    MarketSummary,
    market_service,
    market_summary,
)
from backend.market.indicators import (
    FEAR_GREED,
    INDICATORS,
    MONTHLY_INDICATORS,
    OPTIONAL_INDICATORS,
    OPTIONAL_WARNINGS,
    PUT_CALL,
    SPX,
    VOLATILITY_IDS,
    MarketIndicator,
    MarketSnapshot,
    _indicator,
    merge_equity_history,
)
from backend.market.intraday import INTRADAY_SYMBOLS
from backend.market.sessions import EASTERN, latest_close_check


class _Chart(MarketSnapshot):
    # The publication day may differ from the last trading day.
    slot: date


class _Repair(NamedTuple):
    source: datetime
    session: date
    retry_at: datetime
    market: MarketSnapshot

    def matches(self, saved: MarketSnapshot, day: date) -> bool:
        return self.source == saved.as_of and self.session == day


MODELS = {"market": MarketSnapshot, "earnings": EarningsCalendar, "calendar": EconomicCalendar}
# Fixed views of a single successful publication, never additional scheduled jobs.
CHARTS = tuple(CHART_PREVIEWS)
_MARKET_IDS = frozenset(info.id for info in INDICATORS)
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
_repair: _Repair | None = None
_OPENING_QUOTES = {*INTRADAY_SYMBOLS, SPX.id}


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
    def exists(self, path: str) -> bool:
        from vercel.blob import BlobNotFoundError
        from vercel.blob.sync import head_blob
        try:
            head_blob(path)
            return True
        except BlobNotFoundError:
            return False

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
    data = _READ_MODELS[section].model_validate_json(body)
    # Retired feeds in immutable snapshots must not become required for the next publication.
    if isinstance(data, MarketSnapshot) and section != "crypto":
        retired = tuple(s.label + ": " for s in data.indicators if s.id not in _MARKET_IDS)
        if retired:
            data.indicators = [s for s in data.indicators if s.id in _MARKET_IDS]
            data.warnings = [w for w in data.warnings if not w.startswith(retired)]
            if isinstance(data, MarketSummary):
                data.partial_history = [key for key in data.partial_history if key in _MARKET_IDS]
    return data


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
    if series.id != section or not series.history_matches_latest:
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
    if section == "settlement" or section in _MARKET_VIEWS:
        # Charts and overnight updates only apply to their own evening publication.
        data = _read_valid(section, _key(section, today))
        return (today, data) if data is not None else None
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


def _cached(section: str, slot: date) -> SavedSnapshot | None:
    with _locks[section]:
        cached = _memory.get(section)
        # A completed daily market blob cannot change. Keep checking for a
        # missing publication when we've only found an older day (or nothing).
        immutable = section in {"market", "settlement"} or section in _MARKET_VIEWS
        complete = immutable and cached and cached[2] and cached[2][0] == slot
        if cached and cached[1] == slot and (complete or cached[0] > time.monotonic()):
            found = cached[2]
        else:
            try:
                found = _load(section, slot)
            except Exception as exc:
                # A warm instance can reuse the last snapshot during a storage outage.
                log.warning("Snapshot read failed for %s (%s)", section, type(exc).__name__)
                found = cached[2] if cached and section not in _MARKET_VIEWS and section != "settlement" else None
            ttl = 300 if found or section == "settlement" else 30
            _memory[section] = (time.monotonic() + ttl, slot, found)
    return found


def _with_settlement(market: MarketSnapshot, slot: date, now: datetime) -> MarketSnapshot:
    # Use the publication slot, including on holidays. Check before daily repair
    # so a complete set of closing prices cannot hide a late monthly release.
    if (now.astimezone(UTC) - timedelta(hours=4)).date() <= slot:
        return market
    if not _monthly_pending(market, slot) and not pending_closes(market, slot, settle=True):
        return market
    found = _cached("settlement", slot)
    if found and isinstance(found[1], MarketSnapshot) and _market_usable(found[1], market):
        return market_summary(found[1]) if isinstance(market, MarketSummary) else found[1]
    return market


def read_snapshot(section: str) -> SnapshotBody | None:
    """Return a request-specific view of the validated feed, ready for FastAPI."""
    if section not in _READ_MODELS or not _configured():
        return None
    now = datetime.now(EASTERN)
    slot = _slot(now)
    found = _cached(section, slot)
    if not found:
        return None
    saved, body = found
    if section in CHARTS and not _valid_chart(section, slot, body):
        return None
    if isinstance(body, MarketSnapshot) and section not in {"crypto", "settlement"}:
        body = _with_settlement(body, saved, now)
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


def _fetch(section: str, previous: SnapshotBody | None = None):
    if section == "market":
        return market_service().snapshot(previous=previous if isinstance(previous, MarketSnapshot) else None)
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
    if fresh.id in CHARTS or (fresh.id in VOLATILITY_IDS and fresh.as_of == saved.as_of):
        # A settlement can overlap only at the verified latest close when
        # the prior session was missing from the original publication.
        return merge_equity_history(fresh, saved)
    if fresh.id in MONTHLY_INDICATORS or fresh.id == PUT_CALL.id:
        # The current report can omit older dates. Keep them and recompute the change.
        values = {p.date: p.value for p in saved.history}
        values.update((p.date, p.value) for p in fresh.history)
        return _indicator(OPTIONAL_INDICATORS[fresh.id], sorted(values.items()))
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
        if not saved.as_of or saved.value is None:
            continue
        index = next((i for i, row in enumerate(indicators) if row.id == saved.id), None)
        if saved.id in {"spy", "qqq"}:
            # Leave missing, malformed or older required quotes for _market_usable to reject.
            if index is None or not saved.history_matches_latest:
                continue
            fresh = indicators[index]
            if not fresh.history_matches_latest or fresh.as_of < saved.as_of:
                continue
            merged = merge_equity_history(fresh, saved)
            indicators[index] = merged or saved
            if merged is None:
                warnings.append(f"{saved.label}: incomplete history, showing the saved reading from {saved.as_of}.")
            continue
        info = OPTIONAL_INDICATORS.get(saved.id)
        if info is None or not info.can_fallback(saved.as_of, today):
            continue
        if info == FEAR_GREED:
            if not 0 <= saved.value <= 100:
                continue
        elif saved.value <= 0:
            continue
        if index is None:
            indicators.append(saved)
        else:
            fresh = indicators[index]
            if fresh.value is not None and fresh.as_of and fresh.as_of >= saved.as_of:
                if info == FEAR_GREED:
                    continue
                merged = _preserve_history(fresh, saved)
                if merged is not None:
                    indicators[index] = merged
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
    # A current close can be missing its 1D baseline. Keep the other periods
    # and let settlement retry the missing return independently.
    sectors = {row.ticker: row.as_of for row in current.sectors if row.as_of}
    # A missing reading or duplicate key must not replace a verified snapshot.
    if not indicators or len(indicators) != len(required):
        return False
    if any(not s.history_matches_latest for s in required if s.id in CHARTS):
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


def _monthly_pending(market: MarketSnapshot, slot: date) -> set[str]:
    # Retry as soon as a release is possible, even during its reporting grace period.
    return {
        s.id for s in market.indicators if s.id in MONTHLY_INDICATORS
        and (s.value is None or not s.as_of or s.as_of < MONTHLY_INDICATORS[s.id].expected_month(slot, grace=False))
    }


def _update_closes(saved: MarketSnapshot, now: datetime, day: date, pending: set[str]) -> MarketSnapshot:
    if not pending:
        return saved
    fresh = market_service().snapshot(only=pending, now=now, previous=saved)
    previous = {s.id: s for s in saved.indicators}
    updates = {}
    for series in fresh.indicators:
        old = previous.get(series.id)
        if (not old or not series.as_of or series.as_of > day or series.value is None
                or (old.as_of and old.value is not None and series.as_of < old.as_of)
                or not series.history_matches_latest):
            continue
        if series.as_of == old.as_of and old.value is not None:
            # Settlement may fill a missing prior session but must not revise the published close.
            if (series.as_of != day or not old.has_prior_gap or series.value != old.value
                    or len(series.history) < 2 or series.has_prior_gap):
                continue
        merged = _preserve_history(series, old)
        if merged is not None:
            updates[series.id] = merged
    sectors = {s.ticker: s for s in fresh.sectors if s.day_pct is not None and s.as_of == day}
    advanced = [
        sectors.get(s.ticker, s) if not s.as_of or s.as_of < day or (s.as_of == day and s.day_pct is None)
        else s for s in saved.sectors
    ]
    if not updates and advanced == saved.sectors:
        return saved
    resolved = tuple(previous[key].label + ": " for key in updates)
    return MarketSnapshot(
        as_of=now, indicators=[updates.get(s.id, s) for s in saved.indicators], sectors=advanced,
        warnings=[w for w in saved.warnings if not w.startswith(resolved)],
    )


def current_market(saved: MarketSnapshot, background: BackgroundTasks | None = None) -> MarketSnapshot:
    """Bring prices up to date first. Slow secondary sources can finish after the summary is sent."""
    global _repair
    now = datetime.now(UTC)
    day = latest_close_check(now).date()
    pending = pending_closes(saved, day)
    if not pending or not _configured():
        return saved
    # Concurrent requests can use a verified snapshot while a worker repairs it.
    if not _repair_lock.acquire(blocking=False):
        cached = _repair
        return cached.market if cached and cached.matches(saved, day) else saved
    try:
        cached = _repair
        full = saved
        if cached and cached.matches(saved, day):
            if cached.market.as_of <= now < cached.retry_at:
                return cached.market
            full = cached.market
            pending = pending_closes(full, day)
        if background is not None and pending and pending.isdisjoint(_OPENING_QUOTES):
            background.add_task(_finish_secondary, saved.as_of, full, day, cached)
            return full
        if isinstance(full, (MarketSummary, _Chart)):
            full = read_snapshot("market")
            if not isinstance(full, MarketSnapshot):
                return saved
            pending = pending_closes(full, day)
        if background is not None:
            pending &= _OPENING_QUOTES
        try:
            full = _update_closes(full, now, day, pending)
        except Exception as exc:
            log.warning("Close check failed (%s)", type(exc).__name__)
        remaining = pending_closes(full, day)
        ttl = timedelta(minutes=5) if remaining else timedelta(days=1)
        _repair = _Repair(saved.as_of, day, now + ttl, full)
        if background is not None and remaining - _OPENING_QUOTES:
            background.add_task(_finish_secondary, saved.as_of, full, day, _repair)
        return full
    finally:
        _repair_lock.release()


def _finish_secondary(source: datetime, full: MarketSnapshot, day: date, prior: _Repair | None) -> None:
    global _repair
    with _repair_lock:
        now = datetime.now(UTC)
        # Another request may have finished the same work after this task was queued.
        if _repair is not prior or latest_close_check(now).date() != day:
            return
        if isinstance(full, MarketSummary):
            full = read_snapshot("market")
            if not isinstance(full, MarketSnapshot) or full.as_of != source:
                return
        try:
            full = _update_closes(full, now, day, pending_closes(full, day) - _OPENING_QUOTES)
        except Exception as exc:
            log.warning("Secondary feed refresh failed (%s)", type(exc).__name__)
        _repair = _Repair(source, day, now + timedelta(minutes=5), full)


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


def _save_views(market: MarketSnapshot, today: date, deadline: float, *, repair: bool = False) -> bool:
    complete = True
    written = set()
    for section in _MARKET_VIEWS:
        if time.monotonic() >= deadline:
            return False
        try:
            view = _market_view(section, today, market)
            if view is None:
                continue
            path = _key(section, today)
            if repair and _blobs.exists(path):
                continue
            if section in CHARTS and not _valid_chart(section, today, view):
                complete = False
                continue
            body = view.model_dump_json().encode()
            _blobs.put(path, gzip.compress(body, compresslevel=5))
            written.add("summary" if section == "summary" else "charts")
            with _locks[section]:
                _memory.pop(section, None)
        except Exception as exc:
            complete = False
            log.warning("Could not save %s (%s)", section, type(exc).__name__)
    for section in written:
        if time.monotonic() >= deadline:
            break
        try:
            _prune(section)
        except Exception as exc:
            log.warning("Could not prune %s (%s)", section, type(exc).__name__)
    return complete


def _capture(section: str, today: date, deadline: float, settle: bool) -> str:
    saved = _load(section, today)
    previous = saved[1] if saved else None
    views_ok = True
    if saved and saved[0] == today:
        if section != "market":
            return "already_saved"
        # A previous run can have committed the immutable market file before timing out.
        views_ok = _save_views(previous, today, deadline, repair=True)
        existing = "already_saved" if views_ok else "views_partial"
        # The second job can extend the evening snapshot, never overwrite it.
        if not settle:
            return existing
        now = datetime.now(UTC)
        daily = pending_closes(previous, today, settle=True) if latest_close_check(now).date() == today else set()
        pending = daily | _monthly_pending(previous, today)
        if not pending:
            return existing
        section = "settlement"
        if _read_valid(section, _key(section, today)) is not None:
            return existing
        result = _update_closes(previous, now, today, pending)
        if result is previous:
            # No new monthly release is a normal result, even when we are checking early.
            return "upstream_partial" if daily else existing
        if not _market_usable(result, previous):
            return "upstream_partial"
    else:
        result = MODELS[section].model_validate(_fetch(section, previous))
    if section == "market":
        if previous:
            # An outage tomorrow must not roll back a release recovered overnight.
            previous = _with_settlement(previous, saved[0], datetime.now(UTC))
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
    if section == "market":
        views_ok = _save_views(result, today, deadline)
    return "saved" if views_ok else "views_partial"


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
