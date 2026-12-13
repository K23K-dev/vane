"""Serve the last completed local screen while a refresh runs off the request thread."""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime
from threading import Lock, Thread
from time import monotonic

from fastapi import APIRouter, HTTPException

from quantdesk.cache import DiskCache
from quantdesk.daily_refresh import latest_scheduled_run
from quantdesk.screener.history import price_history
from quantdesk.screener.scan import SNAPSHOT, build_snapshot

log = logging.getLogger(__name__)


class ScreenService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self._lock = Lock()
        self._progress: tuple[int, int] | None = None
        self._retry = 0.0
        self._failed = False

    def _report(self, completed: int, total: int) -> None:
        with self._lock:
            self._progress = completed, total

    def _scan(self) -> None:
        try:
            build_snapshot(self.cache.root, self._report)
            failed = False
        except Exception:
            log.exception("Stock scan failed")
            failed = True
        finally:
            with self._lock:
                self._failed = failed
                self._retry = monotonic() + (300 if failed else 60)
                self._progress = None

    def read(self, refresh: bool = False) -> dict:
        now = datetime.now(UTC)
        age = (now - latest_scheduled_run(now)).total_seconds()
        with self._lock:
            saved = self.cache.get_json("screener", SNAPSHOT, max_age_seconds=age)
            if not saved or refresh:
                if self._progress is None and monotonic() >= self._retry:
                    self._progress = 0, 0
                    Thread(target=self._scan, name="stock-screen", daemon=True).start()
                if not saved:
                    saved = self.cache.get_json("screener", SNAPSHOT, max_age_seconds=7 * 86400)
            completed, total = self._progress or (0, 0)
            active, failed = self._progress is not None, self._failed
        saved = saved or {"stocks": [], "total": total, "as_of": None}
        warning = saved.get("coverage_warning")
        if failed and not active:
            warning = "Refresh failed. Showing the last scan." if saved["stocks"] else "Stock data unavailable. Retry in a few minutes."
        elif saved["stocks"] and not any(s["options"] for s in saved["stocks"]):
            warning = "Cboe options listings are unavailable."
        return {**saved, "completed": completed, "refreshing": active, "warning": warning}

    def history(self, symbol: str) -> dict:
        snapshot = self.cache.get_json("screener", SNAPSHOT, max_age_seconds=7 * 86400)
        row = next((s for s in (snapshot or {}).get("stocks", []) if s["symbol"] == symbol), None)
        if not row:
            raise HTTPException(404, "Ticker is not in the current screen.")
        try:
            history = price_history(symbol, row["as_of"], self.cache)
        except Exception:
            log.debug("Stock history unavailable for %s", symbol, exc_info=True)
            return {"prices": [], "valuations": row["valuations"]}
        # A subsequent split or a stale intraday quote can put the snapshot and
        # downloaded closes on different bases. Don't publish a spurious drop.
        if history["high_close"] and not math.isclose(
            row["price"], history["prices"][-1]["value"], abs_tol=.005, rel_tol=1e-6
        ):
            history["high_close"] = None
        return {**history, "valuations": row["valuations"]}


def screener_router(cache: DiskCache) -> APIRouter:
    router = APIRouter()
    service = ScreenService(cache)
    router.add_api_route("/api/screener", service.read, methods=["GET"])
    router.add_api_route("/api/screener/{symbol}/history", service.history, methods=["GET"])
    return router
