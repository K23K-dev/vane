import pytest

from quantdesk.screener.filings import history, parse_filings


def report(period, end, filed, *, start, sales, income, extra=()):
    def fact(item, val, since=None, unit="USD"):
        return dict(form="10-K" if period in ("FY", "Q4") else "10-Q", fp=period,
                    filed=filed, accn="report-" + end, start=since, end=end,
                    item=item, unit_type=unit, val_text=str(val))

    return [fact("Assets", 500), fact("Revenues", sales, start),
            fact("OperatingIncomeLoss", income, start), *(fact(*values) for values in extra)]


def annual(year, **kwargs):
    return report(kwargs.pop("period", "FY"), f"{year}-12-31", f"{year+1}-02-15",
                  start=f"{year}-01-01", sales=kwargs.pop("sales", 100), income=kwargs.pop("income", 15), **kwargs)


def test_live_annual_includes_q4_designations_and_prefers_consolidated_sales():
    first = "2020-01-01"
    rows = annual(2020, period="Q4", extra=[
        ("RevenueFromContractWithCustomerExcludingAssessedTax", 140, first),
        ("ProfitLoss", 10, first),
        ("WeightedAverageNumberOfSharesOutstandingBasic", 30, first, "shares"),
        ("EffectiveIncomeTaxRateContinuingOperations", .20, first, "pure"),
        ("LongTermDebtNoncurrent", 24),
        ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", 0),
        ("StockholdersEquity", 52),
        ("NetCashProvidedByUsedInOperatingActivities", 25, first),
        ("PaymentsToAcquirePropertyPlantAndEquipment", 3, first),
    ])
    result = parse_filings(reversed(rows + annual(2021)), "2022-02-15")
    row, = result["annual"]
    assert result["quarter"] is None
    assert (row["filed"], row["year"]) == ("2021-02-15", 2020)
    assert (row["revenue"], row["net_income"], row["fcf"], row["shares"]) == (100, 10, 22, 30)
    assert (row["tax_rate"], row["invested_capital"], row["debt"]) == (.20, 76, 24)


def test_caps_years_and_never_counts_current_maturities_twice():
    rows = [fact for year in range(2010, 2024) for fact in annual(year)]
    rows += annual(2024, extra=[("LongTermDebt", 18), ("LongTermDebtCurrent", 4), ("CommercialPaper", 1)])
    years = parse_filings(rows, "2025-04-01")["annual"]
    assert [row["year"] for row in years] == list(range(2013, 2025))
    assert years[-1]["debt"] == 19
    assert years[-1]["fcf"] is None
    assert years[-2]["debt"] is None


def test_standalone_quarter_ignores_ytd_amendments_and_future_filings():
    rows = []
    for year, revenue, op in [(2023, 80, 18), (2024, 100, 21), (2025, 110, 22), (2026, 120, 32)]:
        rows += report("Q2", f"{year}-06-30", f"{year}-07-31", start=f"{year}-04-01",
                       sales=revenue, income=op, extra=[("Revenues", 300, f"{year}-01-01"),
                       ("OperatingIncomeLoss", 100, f"{year}-01-01")])
    rows += [dict(r, form="10-Q/A", accn="amend", val_text="5") for r in rows[-10:-5]]
    data = parse_filings(reversed(rows), "2026-07-31")
    assert not data["annual"]
    quarter = data["quarter"]
    assert quarter["end"] == "2025-06-30"
    assert quarter["growth"] == pytest.approx(10)
    assert quarter["prior_growth"] == pytest.approx(25)
    assert quarter["margin"] == pytest.approx(20)
    assert quarter["prior_margin"] == pytest.approx(21)


def test_fourth_quarter_requires_matching_fiscal_start_and_comparable_year():
    rows = []
    for year in (2022, 2023, 2024):
        rows += report("Q3", f"{year}-09-30", f"{year}-11-01", start=f"{year}-01-01",
                       sales=80, income=8, extra=[("Revenues", 25, f"{year}-07-01")])
        rows += annual(year, period="Q4" if year == 2023 else "FY", sales=110 if year == 2024 else 100,
                       income=14)
    q = parse_filings(rows, "2025-03-01")["quarter"]
    assert q == {"end": "2024-12-31", "growth": 50, "margin": 20, "prior_growth": 0, "prior_margin": 30}
    missing = [r for r in rows if r["end"] != "2023-09-30"]
    assert parse_filings(missing, "2025-03-01")["quarter"] is None
    for row in rows:
        if row["end"] == "2024-09-30" and row["start"] == "2024-01-01":
            row["start"] = "2024-01-02"
    assert parse_filings(rows, "2025-03-01")["quarter"] is None


def test_uncertain_growth_stays_missing_and_quarter_never_falls_back_to_an_older_period():
    rows = []
    for year in (2021, 2023, 2024):
        rows += report("Q1", f"{year}-03-31", f"{year}-04-28", start=f"{year}-01-01",
                       sales=200, income=60, extra=[("OperatingIncomeLoss", 55, f"{year}-01-01")])
    q = parse_filings(rows, "2025-06-01")["quarter"]
    assert q["growth"] == 0 and q["prior_growth"] is None and q["margin"] is None
    rows += report("Q2", "2024-06-30", "2024-07-22", start="2024-04-01", sales=100, income=20)
    assert parse_filings(rows, "2025-06-01")["quarter"] is None
    assert parse_filings([], "2025-06-01") == {"quarter": None, "annual": []}


def test_live_aliases_use_reported_balances_and_leave_replay_unchanged():
    first = "2022-01-01"
    rows = annual(2022, extra=[
        ("CommonStockSharesIssued", 100, None, "shares"), ("TreasuryStockShares", 20, None, "shares"),
        ("LongTermDebt", 100), ("LongTermDebtNoncurrent", 100), ("CommercialPaper", 3),
        ("IncomeTaxExpenseBenefit", 4, first),
        ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterest"
         "AndIncomeLossFromEquityMethodInvestments", 20, first),
    ])
    row, = parse_filings(rows, "2023-03-01")["annual"]
    assert (row["shares"], row["debt"], row["tax_rate"]) == (80, 103, .2)
    replay, = history(rows)
    assert replay["shares"] is replay["debt"] is replay["tax_rate"] is None


def test_combined_share_count_and_conflicting_debt_maturities():
    rows = annual(2022, extra=[
        ("WeightedAverageNumberOfShareOutstandingBasicAndDiluted", 55, "2022-01-01", "shares"),
        ("LongTermDebt", 100), ("LongTermDebtNoncurrent", 100),
        ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", 5),
    ])
    row, = parse_filings(rows, "2023-03-01")["annual"]
    assert row["shares"] == 55 and row["share_basis"] == "annual average"
    assert row["debt"] is None


@pytest.mark.parametrize("tag,other", [
    ("SalesRevenueGoodsNet", [("GrossProfit", 40), ("CostOfGoodsSold", 60)]),
    ("SalesRevenueServicesNet", [("CostsAndExpenses", 85)]),
])
def test_single_sales_line_requires_independent_confirmation(tag, other):
    for amount in (100, 80):
        rows = annual(2022, extra=[(key, v, "2022-01-01") for key, v in [(tag, amount), *other]])
        rows = [row for row in rows if row["item"] != "Revenues"]
        row, = parse_filings(rows, "2023-03-01")["annual"]
        assert row["revenue"] == (100 if amount == 100 else None)
        assert history(rows)[0]["revenue"] is None
