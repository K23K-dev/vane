"""Offline contract and finite-value checks for the USD issuer engine."""
from __future__ import annotations

from copy import deepcopy
from datetime import UTC, date, datetime
from math import isfinite, sqrt

import pytest

from backend.screener import issuers

AS_OF = date(2026, 2, 2)
END = date(2025, 12, 31)
PRIOR = date(2024, 12, 31)
QUARTERS = [PRIOR, date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), END]


def timestamp(day, hour=0):
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp())


@pytest.fixture
def summary():
    return {
        "price": {"symbol": "ABC", "quoteType": "EQUITY", "currency": "USD",
                  "marketCap": 110, "regularMarketPrice": 11},
        "financialData": {"financialCurrency": "USD", "earningsGrowth": 0.20},
        "defaultKeyStatistics": {"trailingEps": 1.2, "mostRecentQuarter": timestamp(END)},
        "summaryDetail": {"trailingAnnualDividendRate": 0.5, "dividendRate": 0.6},
        "assetProfile": {"sectorKey": "technology", "industryKey": "software", "fullTimeEmployees": 5},
        "earningsTrend": {"trend": [
            {"period": "0q", "endDate": "2026-03-31", "earningsEstimate": {"avg": 999}},
            {"period": "+1y", "endDate": "2027-12-31", "earningsEstimate": {"avg": 99}},
            {"period": "0y", "endDate": "2026-12-31",
             "earningsEstimate": {"avg": {"raw": 2}, "numberOfAnalysts": {"raw": 3}, "earningsCurrency": "USD"},
             "revenueEstimate": {"avg": {"raw": 120}, "numberOfAnalysts": {"raw": 3}, "revenueCurrency": "USD"}},
        ]},
        "earnings": {"financialCurrency": "USD", "earningsChart": {"quarterly": [
            {"periodEndDate": timestamp(END), "reportedDate": timestamp(AS_OF, 19), "actual": 0.35},
        ]}},
    }


@pytest.fixture
def tables():
    current = {
        "TotalAssets": 150, "CurrentAssets": 50, "CurrentLiabilities": 25,
        "TotalDebt": 40, "CurrentDebtAndCapitalLeaseObligation": 10, "LongTermDebtAndCapitalLeaseObligation": 30,
        "CashAndCashEquivalents": 15, "CashCashEquivalentsAndShortTermInvestments": 20,
        "Inventory": 5, "Receivables": 10, "NetPPE": 20, "GoodwillAndOtherIntangibleAssets": 7, "Goodwill": 4,
        "StockholdersEquity": 60, "CommonStockEquity": 60, "TotalEquityGrossMinorityInterest": 60,
        "RetainedEarnings": 24, "OrdinarySharesNumber": 10,
    }
    old = {**current, "TotalAssets": 125, "CurrentAssets": 35, "StockholdersEquity": 45, "TotalDebt": 50,
           "CommonStockEquity": 45, "TotalEquityGrossMinorityInterest": 45, "OrdinarySharesNumber": 12}
    earnings = {
        "NetIncome": 12, "NetIncomeCommonStockholders": 12, "DilutedNIAvailtoComStockholders": 12,
        "NetIncomeFromContinuingOperationNetMinorityInterest": 12, "OperatingIncome": 20,
        "OperatingRevenue": 100, "CostOfRevenue": 60, "GrossProfit": 40, "ResearchAndDevelopment": 7,
        "ReconciledDepreciation": 5, "InterestExpense": 2, "SellingGeneralAndAdministration": 10,
        "PretaxIncome": 15, "CapitalExpenditure": -6, "OperatingCashFlow": 22,
        "FinancingCashFlow": -3, "InvestingCashFlow": -7, "CommonStockDividendPaid": -5,
        "CashDividendsPaid": -5, "NetCommonStockIssuance": -4, "CommonStockPayments": -4,
        "NetInterestIncome": 45, "NonInterestIncome": 55, "CreditLossesProvision": -4,
    }
    old_earnings = {key: value / 2 for key, value in earnings.items()}
    old_earnings.update(GrossProfit=15, CostOfRevenue=35)
    return {
        "3M": {d: deepcopy(old if d == PRIOR else current) for d in QUARTERS},
        "TTM": {END: earnings},
        "12M": {END: {**current, **earnings}, PRIOR: {**old, **old_earnings},
                date(2023, 12, 31): {**old, **old_earnings}},
    }


@pytest.fixture
def chart():
    dates = [date(2021, 12, 1)] + [date(y, m, 1) for y in range(2022, 2026) for m in range(1, 13)]
    return {"chart": {"result": [{
        "meta": {"symbol": "ABC", "instrumentType": "EQUITY", "currency": "USD", "dataGranularity": "1mo"},
        "timestamp": [timestamp(day) for day in dates],
        "indicators": {"quote": [{"close": [8 if d.year < 2025 else 10 for d in dates]}]},
        "events": {"dividends": {
            str(i): {"date": timestamp(date(2022 + i, 3, 2)), "amount": value}
            for i, value in enumerate([0.2, 0.25, 0.25, 0.5])
        }},
    }]}}


def calc(summary, tables, chart=None):
    return issuers._calculate("ABC", 10, summary, AS_OF, tables, chart or {})


def test_all_issuer_ids_are_computed_and_finite(summary, tables, chart):
    company = calc(summary, tables, chart)
    summary["assetProfile"].update(sectorKey="financial-services", industryKey="banks-regional")
    bank = calc(summary, tables, chart)
    assert {"S105", "S120", "S189", "S261"} <= set(issuers.FIELDS)
    assert set(company) | set(bank) == set(issuers.FIELDS) | {"period", "balance", "annual", "forecast"}
    for key in issuers.FIELDS:
        value = company.get(key, bank.get(key))
        assert isfinite(value), key
    assert set(company).isdisjoint({"S119", "S120"})
    assert bank["S119"] == 100 and bank["S120"] == 96
    assert set(bank).isdisjoint({"S153", "S185", "S225", "S253", "S235", "S215", "S113"})


def test_periods_flows_per_share_and_balance_identities(summary, tables, chart):
    r = calc(summary, tables, chart)
    assert r["period"] == r["balance"] == r["annual"] == END.isoformat()
    assert r["forecast"] == "2026-12-31"
    assert r["S105"] == pytest.approx(12 / 10.4)
    assert r["S108"] == 1.2 and r["S110"] == 0.35
    assert r["S111"] == 25 and r["S126"] == 100
    assert r["S127"] == 6 and r["S135"] == 16 and r["S131"] == -7
    assert r["S142"] == 20 and r["S151"] == 90
    assert r["S152"] == 12 and r["S153"] == 120 and r["S162"] == 100
    assert r["S163"] == pytest.approx(100 * (100 / 96 - 1))
    assert r["S176"] == 100 and r["S182"] == 100
    assert r["S183"] == pytest.approx(20)
    assert r["S188"] == 6 and r["S190"] == 4
    assert r["S192"] == 22 / 5 and r["S193"] == 2 and r["S196"] == 2
    assert r["S201"] == 12.5 and r["S205"] == 2.5 and r["S210"] == 16
    assert r["S213"] == pytest.approx(sqrt(22.5 * 1.2 * 6))
    assert r["S227"] == 45 / 25 and r["S229"] == 0.07
    assert r["S230"] == pytest.approx(1200 / 137.5)
    assert r["S233"] == pytest.approx(1200 / 52.5)
    assert r["S235"] == pytest.approx(1200 / 97.5)
    assert r["S239"] == 20 and r["S240"] == 10 and r["S246"] == 190 / 150
    assert r["S243"] == -2 and r["S245"] == 5.3 and r["S249"] == 4


def test_forecasts_and_scenarios_are_distinct(summary, tables):
    r = calc(summary, tables)
    assert r["S109"] == 2 and r["S124"] == 120
    assert r["S161"] == 1 and r["S169"] == 5 and r["S175"] == 100 / 120
    assert r["S112"] == 30 and r["S113"] == 24 and r["S125"] == 12
    assert r["S155"] == 4 and r["S157"] == 5
    for key in ("S112", "S113", "S125", "S155", "S157"):
        assert issuers.FIELDS[key][2].startswith("Model")
    target = summary["earningsTrend"]["trend"][-1]
    target["earningsEstimate"]["numberOfAnalysts"] = 0
    target["revenueEstimate"]["revenueCurrency"] = "JPY"
    assert set(calc(summary, tables)).isdisjoint({"S109", "S124", "S112", "S113", "S155", "S161", "S169", "S175"})


def test_annual_scores_and_explicit_issuance(summary, tables, chart):
    r = calc(summary, tables, chart)
    assert r["S185"] == pytest.approx(1.2 * 25/150 + 1.4 * 24/150 + 3.3 * 20/150 + 0.6 * 100/90 + 100/150)
    assert r["S225"] == 9
    assert r["S253"] == pytest.approx(-4.336 - 4.513 * 12/150 + 5.679 * 90/150 + 0.004 * 2)
    del tables["12M"][END]["CommonStockPayments"]
    assert "S225" not in calc(summary, tables, chart)
    tables["12M"][END]["CommonStockIssuance"] = 1
    assert calc(summary, tables)["S225"] == 8


def test_dividend_streaks_do_not_bridge_missing_chart_months(summary, tables, chart):
    r = calc(summary, tables, chart)
    assert r["S254"] == 1 and r["S255"] == 4
    assert r["S256"] == pytest.approx(50 / 1.2) and r["S257"] == 0.5
    assert r["S258"] == 100 and r["S259"] == 5 and r["S260"] == 6 and r["S261"] == 5
    chart["chart"]["result"][0]["indicators"]["quote"][0]["close"][-3] = None
    assert set(calc(summary, tables, chart)).isdisjoint({"S254", "S255", "S258"})
    chart["chart"]["result"][0]["meta"]["symbol"] = "OTHER"
    assert set(calc(summary, tables, chart)).isdisjoint({"S163", "S185"})


def test_lagging_balance_sheet_keeps_only_aligned_calculations(summary, tables, chart):
    del tables["3M"][END]
    result = calc(summary, tables, chart)
    assert result["period"] == END.isoformat()
    assert result["balance"] == "2025-09-30"
    assert result["S144"] == 150 and result["S126"] == 100
    assert set(result).isdisjoint({"S105", "S154", "S187", "S198", "S230", "S243", "S235", "S240"})


def test_negative_and_unusable_denominators(summary, tables):
    summary["defaultKeyStatistics"]["trailingEps"] = -2
    tables["3M"][END]["CurrentLiabilities"] = 0
    tables["3M"][END]["CommonStockEquity"] = -10
    tables["TTM"][END]["CapitalExpenditure"] = 3
    tables["TTM"][END]["InterestExpense"] = 0
    r = calc(summary, tables)
    assert r["S152"] == -20 and r["S188"] == -1
    assert set(r).isdisjoint({"S127", "S135", "S164", "S168", "S196", "S201", "S213", "S227", "S256"})


def test_splits_suppress_historical_share_reconstructions(summary, tables, chart):
    summary["defaultKeyStatistics"]["lastSplitDate"] = timestamp(date(2025, 10, 1))
    r = calc(summary, tables, chart)
    assert r["S188"] == 6
    assert set(r).isdisjoint({"S105", "S163", "S242"})
    summary["defaultKeyStatistics"]["lastSplitDate"] = timestamp(date(2026, 1, 15))
    assert set(calc(summary, tables, chart)).isdisjoint({"S188", "S185", "S240", "S249"})


def test_release_after_session_end_is_unavailable(summary, tables):
    summary["earnings"]["earningsChart"]["quarterly"][0]["reportedDate"] = timestamp(AS_OF, 22)
    assert "S110" not in calc(summary, tables)


def test_partial_feeds_do_not_mix_currency_period_symbols_or_dates(monkeypatch, summary):
    def series(symbol, kind, **kwargs):
        record = dict(currencyCode="USD", periodType="3M", asOfDate="2025-12-31", reportedValue={"raw": 10})
        return {"meta": {"symbol": [symbol], "type": [kind]}, kind: [None, {**record, **kwargs}]}

    response = {"timeseries": {"result": [
        series("ABC", "quarterlyTotalAssets"), series("ABC", "quarterlyCurrentAssets", currencyCode="GBP"),
        series("XYZ", "quarterlyCurrentLiabilities"), series("ABC", "quarterlyTotalDebt", periodType="12M"),
        series("ABC", "quarterlyGoodwill", reportedValue={"raw": float("nan")}),
        series("ABC", "quarterlyTotalAssets", asOfDate="2026-03-31"),
        series("ABC", "quarterlyInventory", reportedValue={"raw": True}),
    ]}}
    assert issuers._statements(response, "ABC", AS_OF)["3M"] == {END: {"TotalAssets": 10.0}}
    calls = []

    def fake(path, **params):
        calls.append(path)
        return response if "timeseries" in path else {}

    monkeypatch.setattr(issuers, "_get", fake)
    result = issuers.issuer_metrics("ABC", 10, summary, AS_OF.isoformat())
    assert result["S144"] == 10 and result["S108"] == 1.2
    assert set(result).isdisjoint({"S146", "S147", "S148", "S196", "period"})
    assert len(calls) == 2


@pytest.mark.parametrize("field,value", [("symbol", "XYZ"), ("quoteType", "ETF"), ("currency", "GBP")])
def test_invalid_issuer_identity_is_rejected_without_contact(monkeypatch, summary, field, value):
    monkeypatch.setattr(issuers, "_get", lambda *a, **kw: pytest.fail("Unexpected network access"))
    summary["price"][field] = value
    assert issuers.issuer_metrics("ABC", 10, summary, AS_OF.isoformat()) == {}


def test_optional_series_failure_preserves_quote_fields(monkeypatch, summary):
    summary.update(earnings=None, earningsTrend=None)
    monkeypatch.setattr(issuers, "_get", lambda *a, **kw: {"timeseries": None, "chart": {"result": [None]}})
    result = issuers.issuer_metrics("ABC", 10, summary, AS_OF.isoformat())
    assert result["S108"] == 1.2 and result["S162"] == 100
    assert set(result).isdisjoint({"S109", "S110", "S135", "S254", "annual", "period", "balance", "forecast"})


def test_foreign_reporting_currency_is_rejected_without_contact(monkeypatch, summary):
    summary["financialData"]["financialCurrency"] = "EUR"
    monkeypatch.setattr(issuers, "_get", lambda *a, **kw: pytest.fail("Unexpected network access"))
    assert issuers.issuer_metrics("ABC", 10, summary, AS_OF.isoformat()) == {}


def test_a_prior_interest_line_cannot_fill_missing_current_borrowing_cost(summary, tables):
    del tables["TTM"][END]["InterestExpense"]
    del tables["12M"][END]["InterestExpense"]
    r = calc(summary, tables)
    assert set(r).isdisjoint({"S201", "S202", "S207", "S215"})
    assert r["S111"] == 25


def test_share_count_proxy_checks_income_basis_and_recent_quarter(summary, tables):
    tables["TTM"][END]["DilutedNIAvailtoComStockholders"] = 1200
    assert "S240" not in calc(summary, tables)
    tables["TTM"][END]["DilutedNIAvailtoComStockholders"] = 12
    summary["defaultKeyStatistics"]["mostRecentQuarter"] = timestamp(PRIOR)
    assert "S240" not in calc(summary, tables)


def test_estimates_are_explicit_and_reconcile_across_statement_lines(summary, tables):
    r = calc(summary, tables)
    assert "S170" not in r and "S170" not in issuers.FIELDS
    assert set(issuers.SCENARIOS) == {
        key for key, definition in issuers.FIELDS.items()
        if len(definition) == 3 and definition[2].startswith("Model ")
    }
    assert all("Vane scenario" in issuers.FIELDS[key][1] for key in issuers.SCENARIOS)
    assert r["S106"] == 72 and r["S115"] == 48
    assert r["S106"] + r["S115"] == r["S124"] == 120
    assert r["S117"] == pytest.approx(14.4)
    assert r["S123"] == pytest.approx(8.4)
    assert r["S128"] == pytest.approx(7.2)
    assert r["S134"] == pytest.approx(26.4)
    assert r["S136"] == pytest.approx(19.2)
    assert r["S136"] == r["S134"] - r["S128"]
    assert r["S139"] == 24 and r["S145"] == 180 and r["S149"] == 48
    assert r["S107"] == 0.6
    assert r["S189"] == pytest.approx(6 + 14.4 / 10 - 0.6)
    assert r["S165"] == pytest.approx(10 / r["S189"])


@pytest.mark.parametrize("provision,after", [(-5, 95), (0, 100), (4, 104)])
def test_signed_provision_charge_zero_and_release_are_distinct(summary, tables, provision, after):
    summary["assetProfile"].update(sectorKey="financial-services", industryKey="banks-diversified")
    tables["TTM"][END]["CreditLossesProvision"] = provision
    r = calc(summary, tables)
    assert r["S119"] == 100 and r["S120"] == after
    assert set(r).intersection(issuers.SCENARIOS) == {"S107"}
    del tables["TTM"][END]["CreditLossesProvision"]
    assert calc(summary, tables)["S120"] == 96  # annual, exactly the same period
    del tables["12M"][END]["CreditLossesProvision"]
    assert "S120" not in calc(summary, tables)
    tables["TTM"][END]["CreditLossesProvision"] = provision
    del tables["TTM"][END]["NonInterestIncome"]
    del tables["12M"][END]["NonInterestIncome"]
    assert set(calc(summary, tables)).isdisjoint({"S119", "S120"})


def test_vendor_provision_series_uses_original_request_and_rejects_other_currencies(monkeypatch, summary):
    summary["assetProfile"]["industryKey"] = "banks-regional"
    calls = []

    def provider(path, **params):
        calls.append(path)
        if "timeseries" not in path:
            return {}
        assert {"annualCreditLossesProvision", "trailingCreditLossesProvision"} <= set(params["type"].split(","))
        series = []
        for name, amount in (("NetIncome", 22), ("NetInterestIncome", 60), ("NonInterestIncome", 40),
                             ("CreditLossesProvision", -8)):
            key = "trailing" + name
            item = {"currencyCode": "USD", "periodType": "TTM", "asOfDate": END.isoformat(),
                    "reportedValue": {"raw": amount}}
            series.append({"meta": {"symbol": ["ABC"], "type": [key]}, key: [item]})
        series[-1][key].append({**item, "currencyCode": "EUR", "reportedValue": {"raw": -50}})
        return {"timeseries": {"result": series}}

    monkeypatch.setattr(issuers, "_get", provider)
    r = issuers.issuer_metrics("ABC", 10, summary, AS_OF.isoformat())
    assert r["S120"] == 92 and r["period"] == END.isoformat()
    assert len(calls) == 2


def test_financing_and_investing_projections_require_a_recurring_signed_pattern(summary, tables):
    first = date(2023, 12, 31)
    tables["12M"][first]["FinancingCashFlow"] = -1.2  # -2.4% vs -3% twice
    r = calc(summary, tables)
    assert r["S130"] == pytest.approx(-3.6) and r["S132"] == pytest.approx(-8.4)
    tables["TTM"][END]["FinancingCashFlow"] = 3
    tables["12M"][first]["InvestingCashFlow"] = -7  # -14% vs -7% twice
    assert set(calc(summary, tables)).isdisjoint({"S130", "S132"})
    for row in [tables["TTM"][END], *tables["12M"].values()]:
        row["FinancingCashFlow"] = 0.05 * row["OperatingRevenue"]
    assert calc(summary, tables)["S130"] == pytest.approx(6)
    tables["12M"][date(2022, 12, 31)] = tables["12M"].pop(first)
    assert "S130" not in calc(summary, tables)


def test_projected_book_only_accrues_time_left_and_requires_positive_share_basis(summary, tables):
    annual = summary["earningsTrend"]["trend"][-1]
    annual["endDate"] = "2026-03-31"
    assert calc(summary, tables)["S189"] == pytest.approx(6 + (1.44 - 0.6) / 4)
    annual["endDate"] = "2026-04-30"
    assert set(calc(summary, tables)).isdisjoint({"S165", "S189"})
    annual["endDate"] = "2026-12-31"
    tables["3M"][END]["CommonStockEquity"] = -20
    r = calc(summary, tables)
    assert r["S189"] < 0 and "S165" not in r
    summary["defaultKeyStatistics"]["lastSplitDate"] = timestamp(date(2026, 1, 15))
    assert set(calc(summary, tables)).isdisjoint({"S165", "S189"})


def test_missing_or_irregular_inputs_only_suppress_dependent_scenarios(summary, tables):
    del summary["summaryDetail"]["dividendRate"]
    tables["TTM"][END].update(CapitalExpenditure=4, ResearchAndDevelopment=-1)
    r = calc(summary, tables)
    assert set(r).isdisjoint({"S107", "S123", "S128", "S136", "S165", "S189"})
    assert r["S145"] == 180 and r["S134"] == pytest.approx(26.4)
    del tables["3M"][END]
    r = calc(summary, tables)
    assert set(r).isdisjoint({"S139", "S145", "S149", "S155", "S157"})
    assert r["S115"] == 48
    summary["earningsTrend"]["trend"][-1]["revenueEstimate"]["numberOfAnalysts"] = 0
    assert set(calc(summary, tables)).isdisjoint(issuers.SCENARIOS)
