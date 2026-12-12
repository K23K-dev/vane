from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter
from pydantic import AfterValidator

from quantdesk.cache import DiskCache
from quantdesk.option_chain import CallSnapshot, PutSnapshot, Side, normalize_ticker
from quantdesk.put_monitor import CallMonitor, OptionMonitor, PutMonitor, SnapshotT
from quantdesk.settings import Settings, is_hosted

router = APIRouter()
Ticker = Annotated[str, AfterValidator(normalize_ticker)]


@lru_cache(maxsize=24)
def _monitor(ticker: str, side: Side = "put") -> OptionMonitor:
    monitor = CallMonitor if side == "call" else PutMonitor
    return monitor(DiskCache(Settings.from_env().cache_dir), ticker)


def get_puts(ticker: str, expiry: date | None = None, refresh: bool = False) -> PutSnapshot:
    return _monitor(ticker).snapshot(expiry, refresh=refresh)


def _public_snapshot(snapshot: SnapshotT) -> SnapshotT:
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
