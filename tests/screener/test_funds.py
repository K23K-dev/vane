from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import pytest

from backend.market.sessions import EASTERN, previous_trading_day
from backend.screener import fund_ishares as ish
from backend.screener import funds
from backend.screener.fund_mandates import _FAMILIES, mandate


DAY = date(2026, 12, 28)


def history(n, day=DAY):
    days = []
    for _ in range(n):
        days.append(day)
        day = previous_trading_day(day)
    return days


def ts(day, tz=EASTERN):
    return datetime(day.year, day.month, day.day, 10, tzinfo=tz).timestamp()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        raise TimeoutError
    monkeypatch.setattr(funds, "_events", blocked)
    monkeypatch.setattr(ish, "_download", blocked)


@pytest.fixture
def summary():
    return {
        "price": {"quoteType": "ETF", "symbol": "IVV", "currency": "USD", "exchange": "PCX", "exchangeName": "NYSEArca"},
        "fundProfile": {"family": "iShares", "categoryName": "Large Blend",
                        "feesExpensesInvestment": {"annualReportExpenseRatio": 0.0003, "annualHoldingsTurnover": 0.14}},
        "summaryDetail": {"totalAssets": 1_200_000_000, "navPrice": 99.5},
        "defaultKeyStatistics": {"fundInceptionDate": ts(date(2015, 2, 13), UTC)},
        "topHoldings": {"stockPosition": .99, "cashPosition": -.015, "bondPosition": 0,
                        "holdings": [{"symbol": str(i), "holdingPercent": .05} for i in range(10)]},
        "fundPerformance": {"trailingReturns": {"asOfDate": ts(DAY, UTC), "oneYear": 0.29},
                            "trailingReturnsNav": {"oneYear": .16, "threeMonth": -.07, "ytd": 0.0}},
    }


def calculate(summary):
    return funds.fund_metrics("IVV", 101, summary, DAY.isoformat())


def test_ticker_level_quote_expense_performance_and_positions(summary):
    result = calculate(summary)
    assert result["E006"] == "United States" and result["E011"] == "iShares Trust"
    assert result["E107"] == 1_200_000_000 and result["E113"] == 99.5
    assert result["E109"] == pytest.approx(0.03)
    assert result["E112"] == 16 and result["E115"] == pytest.approx(50)
    assert result["E900"] == "2015-02-13" and result["E912"] == DAY.isoformat()
    assert result["E905"] == -1.5 and result["E904"] == 0 and result["E911"] == 0
    assert result["E910"] == pytest.approx(-7)
    # An undated NAV cannot be compared to the closing price.
    assert not result.keys() & {"E022", "E114", "E116", "E117", "E120", "E901", "E902"}
    assert result.keys() <= funds.FIELDS.keys()


@pytest.mark.parametrize("key,bad", [("currency", "EUR"), ("quoteType", "EQUITY"), ("symbol", "VOO")])
def test_rejects_mismatched_metadata(summary, key, bad):
    summary["price"][key] = bad
    assert calculate(summary) == {}


def test_does_not_substitute_undated_returns_or_partial_holdings(summary):
    summary["fundPerformance"]["trailingReturns"]["asOfDate"] = ts(DAY + timedelta(days=1))
    summary["topHoldings"]["holdings"][0]["symbol"] = "1"
    summary["summaryDetail"]["navPrice"] = math.inf
    summary["fundProfile"]["feesExpensesInvestment"]["annualReportExpenseRatio"] = True
    result = calculate(summary)
    assert not result.keys() & {"E109", "E112", "E113", "E115", "E912"}
    assert result["E107"] > 0
    summary["topHoldings"]["holdings"].pop()
    assert "E115" not in calculate(summary)


def test_curated_coverage_unknown_symbols_and_target_multiple(summary):
    for family, names in _FAMILIES.items():
        for symbol in names.split():
            result = mandate(symbol, family)
            assert result.keys() <= funds.FIELDS.keys()
            assert result["E001"] and result["E008"] and result["E103"]
    assert mandate("SH", "ProShares")["E101"] == 0
    assert mandate("SQQQ", "ProShares")["E102"] == -3
    assert mandate("HEFA", "iShares")["E098"] == 1
    assert "E010" not in mandate("JEPI", "JPMorgan")
    summary["fundProfile"]["family"] = "Unknown"
    result = calculate(summary)
    assert result["E001"] == "Equity" and "E010" not in result and "E006" not in result
    summary["price"]["symbol"] = "XYZ"
    result = funds.fund_metrics("XYZ", 40, summary, DAY.isoformat())
    assert result["E913"] == "Unknown" and "E014" not in result


@pytest.fixture
def chart():
    payouts = [date(2026, m, 15) for m in (3, 6, 9, 12)]
    return {"meta": {"symbol": "IVV", "currency": "USD", "instrumentType": "ETF", "dataGranularity": "1d"},
            "timestamp": [ts(d) for d in history(270)],
            "events": {"dividends": {str(i): {"date": ts(d), "amount": 2} for i, d in enumerate(payouts)}}}


def test_regular_payouts_trailing_cash_and_yield(monkeypatch, chart, summary):
    monkeypatch.setattr(funds, "_events", lambda symbol: chart)
    out = calculate(summary)
    assert out["E118"] == "Quarterly" and out["E119"] == 1 and out["E907"] == "2026-12-15"
    assert out["E908"] == 8 and out["E909"] == pytest.approx(800 / 101)
    assert "E121" not in out
    chart["events"]["splits"] = {"x": {"date": ts(DAY)}}
    assert "E908" not in calculate(summary)
    chart["events"].pop("splits")
    chart["timestamp"].pop(40)
    assert "E908" not in calculate(summary)


def test_missing_events_and_foreign_currency_are_not_zeroes(monkeypatch, chart, summary):
    monkeypatch.setattr(funds, "_events", lambda symbol: chart)
    chart.pop("events")
    assert not calculate(summary).keys() & {"E118", "E119", "E120", "E121", "E908"}
    chart["meta"]["currency"] = "CAD"
    assert funds._distributions("IVV", DAY, 100) == ({}, 0)


def test_nav_premium_creation_estimate_and_short_history():
    rows = [["As Of", "NAV per Share", "Shares Outstanding"]]
    rows += [[d.strftime("%b %d, %Y"), "100", str(1000 - i)] for i, d in enumerate(history(22))]
    out = ish._nav(rows, DAY, 98)
    assert out["E022"] == pytest.approx(-2) and out["E114"] == 1000
    assert out["E107"] == 100000 and out["E108"] == pytest.approx(100 * (1000 / 979 - 1))
    assert out["E110"] == 2100 and out["E111"] == 0
    shortened = ish._nav(rows[:6], DAY + timedelta(days=1), 98)
    assert shortened["E901"] == DAY.isoformat()
    assert not shortened.keys() & {"E022", "E108", "E110", "E111"}
    rows[5][-1] = "10000"
    assert "E110" not in ish._nav(rows, DAY, 98)


def test_holdings_lot_grouping_cash_derivatives_and_truncation():
    rows = [["Fund Holdings as of", "Dec 24, 2026"],
            ["Ticker", "Exchange", "Asset Class", "Market Weight", "Location"]]
    rows += [[str(i), "NYSE", "Equity", "3", "United States"] for i in range(30)]
    rows += [["0", "NYSE", "Equity", "1", "United States"],
             ["USD", "--", "Cash", "9", "United States"], ["FUT", "--", "Futures", "0", "--"]]
    out = ish._positions(rows, DAY)
    assert out["E009"] == "North America" and out["E099"] == 1 and out["E104"] == 1
    assert (out["E115"], out["E116"], out["E117"]) == (31, 76, 91)
    assert out["E902"] == "2026-12-24"
    assert ish._positions(rows[:-4], DAY) == {}
    assert ish._positions(rows, DAY - timedelta(days=7)) == {}


def test_income_must_match_ex_date_and_exclude_gains():
    rows = [["Ex-Date", "Total Distribution", "Income", "ST Cap Gains", "LT Cap Gains", "Return of Capital"],
            ["Dec 15, 2026", "1.5", "1.5", "0", "0", "0"]]
    assert ish._income(rows, DAY, 200, 4, "2026-12-15") == {"E120": 3, "E121": 6}
    assert ish._income(rows, DAY, 200, 4, "2026-12-14") == {}
    rows[-1][-1] = ".1"
    assert ish._income(rows, DAY, 200, 4, "2026-12-15") == {}


def test_spreadsheet_preserves_bare_ampersands_and_rejects_unsafe_input():
    raw = (b'<?xml version="1.0"?><Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
           b'<Worksheet ss:Name="Holdings"><Table><Row><Cell><Data>S&P &amp; test</Data></Cell>'
           b'</Row></Table></Worksheet></Workbook>')
    assert ish._sheets(raw)["Holdings"] == [["S&P & test"]]
    for bad in (b"html", b'<?xml version="1.0"?><!DOCTYPE a><a/>', raw + bytes(ish._MAX_BYTES)):
        with pytest.raises(ValueError):
            ish._sheets(bad)
