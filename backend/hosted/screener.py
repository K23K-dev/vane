"""Public, read-only access to published stocks, ETFs and bonds."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from backend.screener.history_projection import HistoryProjection

router = APIRouter(prefix="/api/screener")
Asset = Literal["stock", "etf"]


@router.get("")
def directory(request: Request, asset: Literal["stock", "etf", "bond"] = "stock",
              fund: Literal["LQD", "HYG"] | None = None):
    if asset == "bond":
        if set(request.query_params) - {"asset", "fund"}:
            raise HTTPException(422, "Choose a published bond list.")
        from backend.hosted.bonds import read_bonds
        return JSONResponse(read_bonds(fund))
    if set(request.query_params) - {"asset"}:
        raise HTTPException(422, "Choose a published stock or ETF directory.")
    from backend.screener.hosted_store import directory as published
    # These are already JSON values. Skip a second FastAPI traversal of every listing.
    return JSONResponse(published(asset))


@router.get("/market-cache")
def market_cache(asset: Asset, as_of: date, kind: Literal["history", "details"],
                 version: str = Query(min_length=1, max_length=64), after: str = Query("", max_length=32),
                 fields: str | None = Query(None, min_length=1, max_length=1024),
                 previous: bool = False, series: bool = False):
    from backend.screener.hosted_store import market_cache as published
    projection = HistoryProjection.parse(kind, fields, previous)
    data = published(asset, as_of, kind, projection, after=after, version=version, series=series)
    return JSONResponse(data)
