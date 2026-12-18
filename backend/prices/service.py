from __future__ import annotations

from datetime import UTC, datetime

from backend.errors import SecurityNotFoundError, UpstreamDataError
from backend.prices.base import ChartRange, PriceProvider
from backend.prices.models import ChartResponse, SearchResponse, SecurityMatch

# The price provider serves U.S. listings with dollar-denominated quotes.
US_EXCHANGES = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS", "PNK", "OQB", "OQX", "OEM", "OBB"}


class ChartService:
    def __init__(self, prices: PriceProvider) -> None:
        self.prices = prices

    def search(self, query: str) -> SearchResponse:
        results: list[SecurityMatch] = []
        if query.strip():
            from backend.yahoo_client import Search

            try:
                search = Search(
                    query.strip(), max_results=12, news_count=0, lists_count=0,
                    include_cb=False, recommended=0, timeout=8,
                )
            except Exception as exc:
                raise UpstreamDataError("Yahoo Finance ticker search is unavailable.") from exc
            if not isinstance(search.response.get("quotes"), list):
                raise UpstreamDataError("Yahoo Finance returned an invalid ticker search response.")
            for quote in search.quotes:
                if quote.get("quoteType") not in {"EQUITY", "ETF"} or quote.get("exchange") not in US_EXCHANGES:
                    continue
                symbol = quote.get("symbol")
                if isinstance(symbol, str) and symbol:
                    results.append(SecurityMatch(
                        ticker=symbol,
                        company_name=quote.get("longname") or quote.get("shortname") or symbol,
                        exchange=quote.get("exchDisp") or quote["exchange"],
                    ))
        return SearchResponse(query=query, results=results, fetched_at=datetime.now(UTC))

    def chart(self, ticker: str, chart_range: ChartRange) -> ChartResponse:
        symbol = ticker.strip().upper()
        if "." in symbol and len(symbol.rsplit(".", 1)[1]) == 1:
            symbol = symbol.replace(".", "-")
        security = next((match for match in self.search(symbol).results if match.ticker == symbol), None)
        if security is None:
            raise SecurityNotFoundError(f"Ticker {ticker!r} was not found.")
        history = self.prices.history(security.ticker, chart_range)
        return ChartResponse(
            ticker=security.ticker, company_name=security.company_name, exchange=security.exchange,
            currency=history.currency, as_of=history.bars[-1].date if history.bars else None,
            fetched_at=datetime.now(UTC), sources={"prices": history.source},
            warnings=list(history.warnings), prices=list(history.bars),
        )
