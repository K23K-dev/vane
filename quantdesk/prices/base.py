from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from quantdesk.models import PriceBar

ChartRange = Literal["1y", "3y", "5y", "max"]


@dataclass(frozen=True, slots=True)
class PriceHistoryResult:
    bars: tuple[PriceBar, ...]
    source: str
    currency: str
    context_bars: tuple[PriceBar, ...] = ()
    warnings: tuple[str, ...] = ()


class PriceProvider(Protocol):
    def history(self, ticker: str, chart_range: ChartRange) -> PriceHistoryResult: ...
