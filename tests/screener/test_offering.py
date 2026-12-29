from collections import Counter
from datetime import datetime, timezone

import pytest

from backend.screener import offering
from backend.screener.api import _ETF_CATEGORIES, _STOCK_SECTORS
from backend.screener.offering import offering_metrics


def test_reviewed_coverage():
    def counts(asset, universe):
        return Counter(field for symbol in universe
                       for field in offering_metrics(symbol, asset, 50, "2026-12-28"))

    assert counts("stock", _STOCK_SECTORS) == {
        "S011": 13, "S012": 17, "S013": 17, "S014": 40, "S015": 15, "S920": 40,
    }
    assert counts("etf", _ETF_CATEGORIES) == {"E016": 14, "E017": 44}


def test_original_pricing_and_sale_by_existing_holders():
    result = offering_metrics("META", "stock", 38, "2026-12-28")
    assert result["S011"] == 16_006_877_370
    assert result["S012"] == "2012-05-17"
    assert result["S013"] == 38
    assert result["S015"] == 0
    assert not offering_metrics("META", "stock", 38, "2012-05-16")
    apple = offering_metrics("AAPL", "stock", 22, "2026-12-28")
    assert "S011" not in apple
    assert apple["S015"] == 22300


def test_filing_date_gates_measurement():
    assert "S014" not in offering_metrics("AAPL", "stock", 1, "2026-11-02")
    reviewed = offering_metrics("AAPL", "stock", 1, "2026-11-03")
    assert (reviewed["S014"], reviewed["S920"]) == (21458, "2026-10-23")
    assert all(measured <= filed for measured, filed, _ in offering._HOLDERS.values())


def test_split_basis_and_incomplete_class_history():
    assert "S015" not in offering_metrics("BKNG", "stock", 100, "2026-04-05")
    assert offering_metrics("BKNG", "stock", 16, "2026-04-06")["S015"] == pytest.approx((25 / 6 - 1) * 100)
    assert "S015" not in offering_metrics("GOOGL", "stock", 85, "2026-12-28")
    assert "S015" not in offering_metrics("COST", "stock", 30, "2026-12-28")
    assert "S015" not in offering_metrics("TSLA", "stock", float("nan"), "2026-12-28")
    assert not offering_metrics("GOOG", "stock", 85, "2026-12-28")


def test_incremental_split_check_and_missing_quote(monkeypatch):
    from backend.yahoo_client import YfData

    def timestamp(day):
        return int(datetime(2026, 12, day, tzinfo=timezone.utc).timestamp())

    chart = {
        "meta": {"symbol": "NVDA", "instrumentType": "EQUITY", "currency": "USD", "dataGranularity": "1d"},
        "timestamp": [timestamp(28), timestamp(29)],
        "events": {"splits": {"x": {"date": timestamp(29), "numerator": 2, "denominator": 1}}},
    }
    monkeypatch.setattr(YfData, "get_raw_json", lambda *a, **k: {"chart": {"result": [chart]}})
    offering._extra_splits.cache_clear()
    try:
        assert offering_metrics("NVDA", "stock", 12, "2026-12-29")["S015"] == 95900
        result = offering_metrics("NVDA", "stock", 12, "2026-12-30")
        assert "S015" not in result and result["S013"] == 12
    finally:
        offering._extra_splits.cache_clear()


def test_tax_form_and_domicile_are_independent():
    assert offering_metrics("HEFA", "etf", 0, "2026-12-28") == {"E016": "1099-DIV", "E017": 0}
    assert offering_metrics("SPY", "etf", 0, "2026-12-28") == {"E017": 0}
    assert not offering_metrics("IVV", "stock", 50, "2026-12-28")
    assert not offering_metrics("CSPX.L", "etf", 50, "2026-12-28")
