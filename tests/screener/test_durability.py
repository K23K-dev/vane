import pytest

from quantdesk.screener.durability import durability


@pytest.fixture
def sample():
    # Eleven reports give ten growth intervals. Historical P/E is 16..25,
    # FCF yield is 100 / P/E, and the current multiple ties the 25th percentile.
    rows, closes = [], {}
    for i, year in enumerate(range(2015, 2026)):
        end = f"{year}-12-31"
        rows.append(dict(year=year, end=end, filed=f"{year + 1}-02-01", revenue=1000 + 100 * i,
                         fcf=100 + 10 * i, net_income=100 + 10 * i, shares=10, operating_income=300 + 30 * i,
                         invested_capital=1000, tax_rate=.2))
        closes[end] = (15 + i) * (10 + i)
    stock = dict(as_of="2026-08-18", warnings=[], growth=10, net_leverage=2, drawdown=-15, pe=18, fcf_yield=4.5)
    quarter = dict(end="2026-06-30", growth=10, prior_growth=10, margin=30, prior_margin=30)
    return stock, dict(annual=rows, quarter=quarter), {}, dict(closes=closes, splits={})


def test_ten_year_checks_and_midrank_on_ties(sample):
    result = durability(*sample)
    assert result["compounder"] and result["on_sale"] and not result["risks"]
    assert result["revenue_years"] == result["positive_years"] == result["observations"] == 10
    assert result["fcf_cagr"] == pytest.approx(100 * (2**.1 - 1))
    assert result["median_roic"] == pytest.approx(37.2)
    assert result["median_pe"] == 20.5
    assert result["pe_rank"] == 25 and result["yield_rank"] == 30


@pytest.mark.parametrize("pe,fcf_yield,drop,sale", [
    (18.1, 4.5, -20, False), (None, 100 / 18, -15, True), (18, None, -14.9, False),
    (18, None, None, False), (None, None, -40, False),
])
def test_sale_requires_drawdown_and_either_discount_without_affecting_quality(sample, pe, fcf_yield, drop, sale):
    sample[0].update(pe=pe, fcf_yield=fcf_yield, drawdown=drop)
    result = durability(*sample)
    assert result["compounder"] and result["on_sale"] is sale


def test_rank_needs_seven_pairs_and_uses_prior_close_only(sample):
    closes = sample[3]["closes"]
    for year in range(2016, 2020):
        closes[f"{year+1}-01-01"] = closes.pop(f"{year}-12-31")
    result = durability(*sample)
    assert result["observations"] == 6 and result["compounder"] and not result["on_sale"]
    assert result["pe_rank"] is result["yield_rank"] is None
    closes["2019-12-30"] = closes["2020-01-01"]
    assert durability(*sample)["observations"] == 7


def test_missing_incomplete_gapped_and_stale_records_never_pass(sample):
    stock, filings, financials, prices = sample
    assert not durability(stock, {}, {}, {})["compounder"]
    assert not durability(stock, filings, financials, {})["compounder"]
    stale = dict(stock, as_of="2027-08-18")
    assert not durability(stale, filings, financials, prices)["compounder"]
    filings["annual"].pop(4)
    result = durability(*sample)
    assert result["years"] == 6 and not result["compounder"]
    assert result["revenue_years"] is result["median_roic"] is None


@pytest.mark.parametrize("field,value", [("fcf", 0), ("revenue", None), ("shares", None), ("operating_income", None)])
def test_single_missing_or_failed_required_year_blocks_both_presets(sample, field, value):
    sample[1]["annual"][5][field] = value
    result = durability(*sample)
    assert not result["compounder"] and not result["on_sale"]


def test_growth_counts_and_dilution_cutoffs(sample):
    rows = sample[1]["annual"]
    for i, row in enumerate(rows):
        row["shares"] = 10 * 1.01**i
    for i in (2, 5, 7):
        rows[i]["fcf"] = rows[i - 1]["fcf"]
    for i in (2, 5):
        rows[i].update(revenue=rows[i - 1]["revenue"], operating_income=rows[i - 1]["operating_income"])
    assert durability(*sample)["compounder"]
    rows[7].update(revenue=rows[6]["revenue"], operating_income=rows[6]["operating_income"])
    assert not durability(*sample)["compounder"]


def test_margin_and_leverage_limits_and_minimum_roic_coverage(sample):
    stock, filings, _, _ = sample
    rows = filings["annual"]
    for row in rows[-3:]:
        row["operating_income"] = .28 * row["revenue"]
    for row in rows[1:4]:
        row["tax_rate"] = None
    assert durability(*sample)["compounder"]
    stock["net_leverage"] = 2.01
    assert not durability(*sample)["compounder"]
    stock["net_leverage"] = 2
    rows[4]["tax_rate"] = None
    assert durability(*sample)["median_roic"] is None


def test_same_day_filing_not_used_and_annual_extension_is_not_duplicated(sample):
    stock, filings, financials, _ = sample
    rows = filings["annual"]
    rows[-1]["filed"] = stock["as_of"]
    assert durability(*sample)["years"] == 10
    latest = rows.pop()
    latest.pop("filed")
    financials["annual"] = [dict(rows[-1], revenue=0), latest]
    assert durability(*sample)["compounder"]


def test_split_adjustments_match_price_basis_without_mutating_filings(sample):
    rows = sample[1]["annual"]
    for row in rows[:5]:
        row["shares"] = 5
    sample[3]["splits"] = {"2020-06-01": 2, "2027-01-01": 5}
    result = durability(*sample)
    assert result["compounder"] and result["pe_rank"] == 25
    assert result["annual"][0]["fcf_per_share"] == 10 and rows[0]["shares"] == 5


def test_uncorroborated_spin_off_ratio_is_not_a_share_split(sample):
    sample[3]["splits"] = {"2020-06-01": 1.35}
    result = durability(*sample)
    assert result["annual"][0]["fcf_per_share"] is None
    assert not result["compounder"] and result["fcf_cagr"] is None


def test_consistent_multi_year_sales_slowdown_is_flagged(sample):
    for row, revenue in zip(sample[1]["annual"][-4:], [1800, 2160, 2376, 2494.8]):
        row.update(revenue=revenue, operating_income=.3 * revenue)
    result = durability(*sample)
    assert any("Annual sales growth" in risk for risk in result["risks"])
    assert not result["on_sale"]


@pytest.mark.parametrize("risk", ["sales", "slowdown", "margin", "cash", "returns", "multiple", "warning"])
def test_deterioration_and_extreme_discounts_require_review_even_for_a_compounder(sample, risk):
    stock, filings, _, _ = sample
    if risk == "sales":
        filings["quarter"]["growth"] = -1
    elif risk == "slowdown":
        filings["quarter"]["growth"] = 5
    elif risk == "margin":
        filings["quarter"]["margin"] = 28
    elif risk == "cash":
        filings["annual"][-1]["fcf"] = 165
    elif risk == "returns":
        for row in filings["annual"][-2:]:
            row["tax_rate"] = .6
    elif risk == "multiple":
        stock["pe"] = 10
    else:
        stock["warnings"].append("Historical warning")
    result = durability(*sample)
    assert result["compounder"] and result["risks"] and not result["on_sale"]


@pytest.mark.parametrize("end", ["2025-12-31", "2026-09-30"])
def test_stale_or_future_quarter_cannot_qualify_or_raise_a_false_alarm(sample, end):
    sample[1]["quarter"].update(end=end, growth=-25)
    result = durability(*sample)
    assert not result["recent"] and not result["risks"] and not result["on_sale"]


def test_more_recent_quarter_comparison_uses_corresponding_fiscal_period_and_ignores_future_data(sample):
    sample[1]["quarter"].update(end="2026-03-31")
    sample[2]["quarters"] = [
        dict(end="2025-06-30", revenue=100, operating_income=30),
        dict(end="2026-03-31", revenue=90, operating_income=27),
        dict(end="2026-06-30", revenue=102, operating_income=31),
        dict(end="2026-09-30", revenue=115, operating_income=35),
    ]
    result = durability(*sample)
    assert result["recent"] and result["quarter_end"] == "2026-06-30"
    assert result["risks"] and not result["on_sale"]
