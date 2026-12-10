import os
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from quantdesk.cache import DiskCache
from quantdesk.option_csv import MAX_BYTES, QuoteCsvError, load_csv_puts
from quantdesk.put_monitor import PutMonitor, PutSnapshot
from quantdesk.settings import Settings, is_hosted


router = APIRouter()


@lru_cache(maxsize=1)
def _monitor() -> PutMonitor:
    return PutMonitor(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/puts/QQQ", response_model=PutSnapshot)
def qqq_puts(expiry: date | None = None, refresh: bool = False, source: Literal["auto", "csv"] = "auto") -> PutSnapshot:
    monitor = _monitor()
    if source == "csv":
        now = datetime.now(UTC)
        if monitor.hosted:
            issue = "Import a Cboe CSV to view its quotes in this tab."
            return PutSnapshot(source="Cboe CSV", import_scope="browser", fetched_at=now, expiry=expiry,
                               quote_issue=issue, warnings=[issue])
        try:
            imported = load_csv_puts(monitor.csv_path, expiry, now)
        except QuoteCsvError as exc:
            imported = None
            issue = str(exc)
        else:
            issue = "No recent imported quotes for this expiration."
        if imported is not None:
            return imported
        return PutSnapshot(source="Cboe CSV", fetched_at=now, expiry=expiry, quote_issue=issue, warnings=[issue])
    result = monitor.snapshot(expiry, refresh=refresh)
    if monitor.hosted:
        return result.model_copy(update={"import_scope": "browser"})
    return result


@router.post("/api/puts/QQQ/import", response_model=PutSnapshot)
async def import_qqq_quotes(request: Request, response: Response, expiry: date | None = None) -> PutSnapshot:
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(415, "Upload a QQQ quote-table CSV.")
    target = None if is_hosted() else _monitor().csv_path
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
    temp: Path | None = None
    try:
        with NamedTemporaryFile(dir=target.parent if target is not None else None, suffix=".csv", delete=False) as output:
            temp = Path(output.name)
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, "The QQQ quote CSV exceeds the 16 MB import limit.")
                output.write(chunk)
        try:
            result = await run_in_threadpool(load_csv_puts, temp, expiry, datetime.now(UTC))
        except QuoteCsvError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not result or not any(row.bid and row.ask for row in result.puts):
            if expiry is not None:
                raise HTTPException(422, "This CSV has no recent two-sided QQQ puts for the selected expiration.")
            raise HTTPException(422, "This file has no recent two-sided QQQ puts with an upcoming expiration.")
        if target is not None:
            os.replace(temp, target)
        else:
            result.import_scope = "browser"
        response.headers["Cache-Control"] = "private, no-store"
        return result
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
