from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from backend.errors import SecurityNotFoundError, UpstreamDataError
from backend.prices.models import PriceBar, PriceHistoryResult
from backend.prices.service import ChartService, chart_schedule


@pytest.mark.parametrize(("hour", "through", "retry"), [
    (18, date(2026, 11, 25), "2026-11-27T18:20:00+00:00"),  # Previous session, before Thanksgiving.
    (19, date(2026, 11, 25), "2026-11-27T20:15:00+00:00"),  # Back off after an hour.
    (18, date(2026, 11, 24), "2026-11-30T21:15:00+00:00"),  # Longer suspension.
    (18, date(2026, 11, 27), "2026-11-30T21:15:00+00:00"),  # Latest bar, wait for Monday.
])
def test_completed_session_and_next_chart_check(hour, through, retry):
    completed, refresh = chart_schedule(datetime(2026, 11, 27, hour, 15, tzinfo=UTC), through)
    assert completed == date(2026, 11, 27)
    assert refresh == datetime.fromisoformat(retry)


def test_cached_prices_identify_short_sessions_without_losing_volume():
    data = {"open": 100, "high": 102, "low": 99, "close": 102, "volume": 12345}
    friday = PriceBar.model_validate({**data, "date": "2026-11-27"})
    monday = PriceBar.model_validate({**data, "date": "2026-11-30"})
    assert friday.model_dump()["short_session"] is True
    assert "short_session" not in monday.model_dump()
    assert friday.volume == monday.volume == data["volume"]


def test_search_filters_listings_and_chart_resolves_us_share_class(monkeypatch) -> None:
    quotes = [
        {"symbol": "BRK-B", "quoteType": "EQUITY", "longname": "Berkshire Hathaway", "exchange": "NYQ", "exchDisp": "NYSE"},
        {"symbol": "BRKB.DE", "quoteType": "EQUITY", "exchange": "GER"},
        {"symbol": "BRK-B291221P00350000", "quoteType": "OPTION", "exchange": "OPR"},
    ]
    monkeypatch.setattr("backend.yahoo_client.Search", lambda *args, **kwargs: SimpleNamespace(response={"quotes": quotes}, quotes=quotes))
    bar = PriceBar(date=date(2024, 3, 28), open=500, high=510, low=495, close=505, volume=10000)

    def history(ticker, chart_range):
        assert (ticker, chart_range) == ("BRK-B", "1y")
        return PriceHistoryResult(bars=(bar,), currency="USD", source="fixture")

    service = ChartService(SimpleNamespace(history=history))
    results = service.search("Berkshire").results
    assert [(item.ticker, item.exchange) for item in results] == [("BRK-B", "NYSE")]
    chart = service.chart("brk.b", "1y")
    assert chart.prices == [bar]
    assert chart.as_of == bar.date
    assert chart.previous_session == date(2024, 3, 27)
    assert chart.next_session == date(2024, 4, 1)  # Good Friday ends the trading week on Thursday.
    assert chart.company_name == "Berkshire Hathaway"
    assert chart.sources == {"prices": "fixture"}


def test_chart_distinguishes_no_matches_from_invalid_or_unavailable_search(monkeypatch) -> None:
    service = ChartService(SimpleNamespace())
    monkeypatch.setattr("backend.yahoo_client.Search", lambda *args, **kwargs: SimpleNamespace(response={"quotes": []}, quotes=[]))
    with pytest.raises(SecurityNotFoundError):
        service.chart("NOMATCH", "1y")
    monkeypatch.setattr("backend.yahoo_client.Search", lambda *args, **kwargs: SimpleNamespace(response={}, quotes=[]))
    with pytest.raises(UpstreamDataError):
        service.chart("AAPL", "1y")
