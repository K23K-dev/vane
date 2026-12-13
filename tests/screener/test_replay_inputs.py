import json

from scripts.screen_replay_inputs import annual_asof, company_history, history, load_history


def fact(tag, value, *, start=None, end="2023-12-31", unit="USD", **kwargs):
    return dict(item=tag, val_text=value, unit_type=unit, form="10-K", fp="FY", filed="2024-02-19",
                accn="original", start=start, end=end) | kwargs


def test_only_original_annual_facts_without_future_comparatives():
    rows = [
        fact("Assets", 1_000), fact("OperatingIncomeLoss", 40, start="2023-01-01"),
        fact("OperatingIncomeLoss", 10, start="2023-10-01"),
        fact("OperatingIncomeLoss", 800, start="2023-01-01", form="10-K/A"),
        fact("OperatingIncomeLoss", 700, start="2023-01-01", accn="later", filed="2025-02-10"),
        fact("Assets", 1_100, end="2024-12-31", accn="later", filed="2025-02-10"),
        fact("LongTermDebtNoncurrent", 120), fact("LongTermDebtCurrent", 50),
        fact("CommercialPaper", 10), fact("StockholdersEquity", 200),
        fact("NetCashProvidedByUsedInOperatingActivities", 100, start="2023-01-01"),
        fact("PaymentsToAcquirePropertyPlantAndEquipment", 40, start="2023-01-01"),
        fact("DepreciationAndAmortization", 8, start="2023-01-01"),
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", 400, unit="EUR"),
    ]
    original, later = history(reversed(rows))
    assert original["operating_income"] == 40 and later["operating_income"] is None
    assert (original["debt"], original["invested_capital"]) == (180, 380)
    assert (original["fcf"], original["ebitda"]) == (60, 48)
    assert original["revenue"] is None and original["cash"] is None


def test_review_excludes_same_day_filings_and_later_splits_without_mutating_panel(tmp_path):
    rows = [dict(end=f"{year}-12-31", filed=f"{year+1}-02-01", shares=100) for year in range(2019, 2024)]
    (tmp_path / "statements.json").write_text(json.dumps({"ABC": rows}))
    original = load_history(tmp_path)["ABC"]
    splits = {"2020-01-02": 2, "2022-06-01": 3, "2024-03-01": 5}
    actual = annual_asof(original, "2024-02-01", splits)
    assert [y["shares"] for y in actual] == [None, 300, 300, 100]
    assert actual[-1]["end"] == "2022-12-31"
    assert original == rows
    assert [y["shares"] for y in annual_asof(rows, "2024-02-02", splits)] == [300, 300, 100, 100]
    assert not annual_asof(rows[:2] + rows[3:], "2024-02-02", splits)
    assert not annual_asof(rows, "2026-01-01", splits)


def test_sec_payload_filters_conflicting_values_and_obvious_share_unit_errors():
    def units(tag, values, unit="USD"):
        return {tag: {"units": {unit: [dict(accn="k", form="10-K", fp="FY", filed="2021-03-01",
                                            end="2020-12-31", val=v) for v in values]}}}

    data = (units("Assets", [500]) | units("DebtCurrent", [20, 10]) |
            units("LongTermDebtNoncurrent", [4]) | units("NetIncomeLoss", [2e9]) |
            units("EarningsPerShareBasic", [2], "USD/shares") |
            units("WeightedAverageNumberOfSharesOutstandingBasic", [1e6], "shares"))
    row, = company_history({"facts": {"us-gaap": data}})
    assert row["debt"] is None
    assert row["shares"] is None
    assert row["net_income"] == 2e9
