from datetime import date
from types import SimpleNamespace

import pytest

from quantdesk.errors import SecurityNotFoundError, UpstreamDataError
from quantdesk.models import PriceBar
from quantdesk.prices.base import PriceHistoryResult
from quantdesk.service import ChartService


def test_search_filters_listings_and_chart_resolves_us_share_class(monkeypatch) -> None:
    quotes = [
        {"symbol": "BRK-B", "quoteType": "EQUITY", "longname": "Berkshire Hathaway", "exchange": "NYQ", "exchDisp": "NYSE"},
        {"symbol": "BRKB.DE", "quoteType": "EQUITY", "exchange": "GER"},
        {"symbol": "BRK-B291221P00350000", "quoteType": "OPTION", "exchange": "OPR"},
    ]
    monkeypatch.setattr("quantdesk.service.yf.Search", lambda *args, **kwargs: SimpleNamespace(response={"quotes": quotes}, quotes=quotes))
    bar = PriceBar(date=date(2026, 12, 9), open=500, high=510, low=495, close=505, volume=10000)

    def history(ticker, chart_range):
        assert (ticker, chart_range) == ("BRK-B", "1y")
        return PriceHistoryResult(bars=(bar,), currency="USD", source="fixture")

    service = ChartService(SimpleNamespace(history=history))
    results = service.search("Berkshire").results
    assert [(item.ticker, item.exchange) for item in results] == [("BRK-B", "NYSE")]
    chart = service.chart("brk.b", "1y")
    assert chart.prices == [bar]
    assert chart.as_of == bar.date
    assert chart.company_name == "Berkshire Hathaway"
    assert chart.sources == {"prices": "fixture"}


def test_chart_distinguishes_no_matches_from_invalid_or_unavailable_search(monkeypatch) -> None:
    service = ChartService(SimpleNamespace())
    monkeypatch.setattr("quantdesk.service.yf.Search", lambda *args, **kwargs: SimpleNamespace(response={"quotes": []}, quotes=[]))
    with pytest.raises(SecurityNotFoundError):
        service.chart("NOMATCH", "1y")
    monkeypatch.setattr("quantdesk.service.yf.Search", lambda *args, **kwargs: SimpleNamespace(response={}, quotes=[]))
    with pytest.raises(UpstreamDataError):
        service.chart("AAPL", "1y")
