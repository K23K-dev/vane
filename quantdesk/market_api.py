from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends

from quantdesk.cache import DiskCache
from quantdesk.market import MarketService, MarketSnapshot
from quantdesk.settings import Settings

router = APIRouter()


@lru_cache(maxsize=1)
def market_service() -> MarketService:
    return MarketService(DiskCache(Settings.from_env().cache_dir))


@router.get("/api/market", response_model=MarketSnapshot)
def market(
    service: Annotated[MarketService, Depends(market_service)],
) -> MarketSnapshot:
    return service.snapshot()
