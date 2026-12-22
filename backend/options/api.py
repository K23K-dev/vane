from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, HTTPException, Response
from pydantic import AfterValidator

from backend.cache import DiskCache
from backend.health import observe
from backend.options.chain import CallSnapshot, PutSnapshot, Side, normalize_ticker
from backend.options.monitor import CallMonitor, OptionMonitor, PutMonitor, SnapshotT
from backend.settings import Settings, is_hosted

router = APIRouter()
Ticker = Annotated[str, AfterValidator(normalize_ticker)]


@lru_cache(maxsize=24)
def _monitor(ticker: str, side: Side = "put") -> OptionMonitor:
    monitor = CallMonitor if side == "call" else PutMonitor
    return monitor(DiskCache(Settings.from_env().cache_dir), ticker)


def get_puts(ticker: str, expiry: date | None = None, refresh: bool = False) -> PutSnapshot:
    return _monitor(ticker).snapshot(expiry, refresh=refresh)


def _public_snapshot(snapshot: SnapshotT) -> SnapshotT:
    observe("options." + snapshot.side, snapshot.quote_as_of or snapshot.quote_date,
            fallback=snapshot.quote_cached or snapshot.quote_fallback)
    # Only the desktop user can configure a provider key.
    if snapshot.quote_setup_required and is_hosted():
        return snapshot.model_copy(update={"quote_setup_required": False})
    return snapshot


@router.get("/api/puts/{ticker}", response_model=PutSnapshot)
def put_chain(ticker: Ticker, expiry: date | None = None, refresh: bool = False) -> PutSnapshot:
    return _public_snapshot(get_puts(ticker, expiry, refresh))


@router.get("/api/calls/{ticker}", response_model=CallSnapshot)
def call_chain(ticker: Ticker, expiry: date | None = None, refresh: bool = False) -> CallSnapshot:
    return _public_snapshot(_monitor(ticker, "call").snapshot(expiry, refresh=refresh))


def _saved_chain(monitor: OptionMonitor[SnapshotT], expiry: date | None, response: Response) -> SnapshotT:
    snapshot = monitor.saved_snapshot(expiry)
    headers = {"Cache-Control": "private, no-store"}
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No recent option chain available.", headers=headers)
    response.headers.update(headers)
    return _public_snapshot(snapshot)


@router.get("/api/puts/{ticker}/saved", response_model=PutSnapshot)
def saved_put_chain(ticker: Ticker, response: Response, expiry: date | None = None) -> PutSnapshot:
    return _saved_chain(_monitor(ticker), expiry, response)


@router.get("/api/calls/{ticker}/saved", response_model=CallSnapshot)
def saved_call_chain(ticker: Ticker, response: Response, expiry: date | None = None) -> CallSnapshot:
    return _saved_chain(_monitor(ticker, "call"), expiry, response)
