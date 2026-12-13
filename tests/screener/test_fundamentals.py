import pytest
from yfinance.exceptions import YFRateLimitError

from quantdesk.screener import fundamentals as feed, valuation_prices, yahoo


def point(value, year=2024, currency="USD", period="12M"):
    return {"asOfDate": f"{year}-09-30", "periodType": period, "currencyCode": currency,
            "reportedValue": {"raw": value}}


def response(**metrics):
    return {"timeseries": {"result": [
        {"meta": {"type": [metric], "symbol": ["BRK-B"]}, metric: values}
        for metric, values in metrics.items()
    ]}}


def test_aligns_statements_by_fiscal_end_and_caches(monkeypatch, tmp_path):
    calls = []

    def download(symbol):
        calls.append(symbol)
        return response(
            annualOperatingRevenue=[point(120), point(100, 2023)],
            annualFreeCashFlow=[point(-3, 2023), point(10)],
            annualTotalDebt=[None, point(0)],
            annualNetIncome=[point(8)],
            annualStockholdersEquity=[point(43)],
            annualOperatingIncome=[point(15)],
            annualTaxRateForCalcs=[point(.25)],
            annualInvestedCapital=[point(50)],
            annualEBIT=[point(16)],
            annualDepreciationAndAmortization=[point(1.5)],
            annualOrdinarySharesNumber=[point(1500)],
            annualCashAndCashEquivalents=[point(5)],
            annualEnterprisesValueEBITDARatio=[point(12.25)],
            annualPeRatio=[point(8.5, currency=None), point(10, 2022), point(-14, 2023)],
        )

    monkeypatch.setattr(feed, "_download", download)
    data = feed.fundamentals("brk.b", tmp_path)
    assert data == {
        "annual": [
            {"year": 2023, "end": "2023-09-30", "revenue": 100, "net_income": None,
             "debt": None, "equity": None, "fcf": -3, "operating_income": None, "tax_rate": None,
             "invested_capital": None, "ebit": None, "da": None, "shares": None, "cash": None, "ev_multiple": None},
            {"year": 2024, "end": "2024-09-30", "revenue": 120, "net_income": 8,
             "debt": 0, "equity": 43, "fcf": 10, "operating_income": 15, "tax_rate": .25,
             "invested_capital": 50, "ebit": 16, "da": 1.5, "shares": 1500, "cash": 5, "ev_multiple": 12.25},
        ],
        "pe_history": [{"end": "2022-09-30", "pe": 10}, {"end": "2024-09-30", "pe": 8.5}],
    }
    assert feed.fundamentals("BRK-B", tmp_path) == data
    assert calls == ["BRK-B"]


def test_an_older_isolated_metric_does_not_extend_the_window(monkeypatch, tmp_path):
    payload = response(
        annualNetIncome=[point(20, year) for year in range(2021, 2025)],
        annualTotalDebt=[point(4, 2020)],
    )
    monkeypatch.setattr(feed, "_download", lambda _: payload)
    data = feed.fundamentals("BRK-B", tmp_path)
    assert [row["year"] for row in data["annual"]] == [2021, 2022, 2023, 2024]
    assert all(row["debt"] is None for row in data["annual"])
    assert feed.fundamentals("BRK-B", tmp_path) == data


def test_separates_quarterly_and_annual_totals(monkeypatch, tmp_path):
    payload = response(
        annualOperatingRevenue=[point(100)],
        quarterlyOperatingRevenue=[point(24, period="3M"), point(0), point(20, 2023, period="3M")],
        quarterlyOperatingIncome=[point(4, period="3M"), point(19, 2023, currency="EUR", period="3M")],
    )
    monkeypatch.setattr(feed, "_download", lambda _: payload)
    data = feed.fundamentals("BRK-B", tmp_path)
    assert data["annual"][0]["revenue"] == 100
    assert data["quarters"] == [{"end": "2023-09-30", "revenue": 20},
                                {"end": "2024-09-30", "revenue": 24, "operating_income": 4}]
    assert feed.fundamentals("BRK-B", tmp_path) == data


def test_drops_non_usd_amounts_and_other_invalid_values():
    data = feed._parse("BRK-B", response(
        annualNetIncome=[point(True), point(19, currency="EUR"), point(10, currency=None)],
        annualOperatingRevenue=[point(20, period="3M"), point(99, 9999), {}],
        annualPeRatio=[point(float("nan")), point(float("inf"))],
        annualStockholdersEquity=[point("45")],
    ))
    assert data == {"annual": [], "pe_history": []}


def test_rejects_wrong_symbol_and_upstream_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(feed, "_download", lambda _: response(annualNetIncome=[point(50)]))
    with pytest.raises(ValueError, match="symbol"):
        feed.fundamentals("AAPL", tmp_path)
    with pytest.raises(ValueError, match="symbol"):
        feed.fundamentals("../AAPL", tmp_path)
    with pytest.raises(ValueError):
        feed._parse("BRK-B", {"timeseries": {"error": "No data", "result": []}})


def test_throttling_pauses_other_symbols_and_charts(monkeypatch, tmp_path):
    calls = []

    class Limited:
        def get_raw_json(self, url, **kwargs):
            calls.append(url)
            raise YFRateLimitError()

    monkeypatch.setattr(yahoo, "YfData", Limited)
    monkeypatch.setattr(yahoo, "_retry_after", 0)
    monkeypatch.setattr(yahoo, "_next_request", 0)
    for symbol in ["AAPL", "BRK-B"]:
        with pytest.raises(YFRateLimitError):
            feed.fundamentals(symbol, tmp_path)
    assert valuation_prices.valuation_prices("V", tmp_path) == {}
    assert len(calls) == 1
