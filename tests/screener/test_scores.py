import pytest

from quantdesk.screener.scan import add_peers, metrics


def year(i):
    return {"year": 2021 + i, "end": str(2021+i) + "-12-31", "revenue": 200, "net_income": 10 * 1.1**i,
            "debt": 30, "equity": 130, "cash": 10, "fcf": 20 + i, "operating_income": 40,
            "tax_rate": .25, "invested_capital": 120 + i * 20, "shares": 100,
            "ebit": 35, "da": 5, "ev_multiple": 10 + i}


def stock(symbol="ABC", sector="Technology", years=None, **changes):
    quote = dict(as_of="2025-06-30", price=40, market_cap=300, pe=11, high_52w=50, avg_200d=50)
    quote.update(changes)
    rows = [year(i) for i in range(4)] if years is None else years
    return dict(symbol=symbol, cik=symbol, sector=sector, industry="Software", **quote,
                **metrics(quote, {"annual": rows}))


def test_quality_uses_average_invested_capital_and_is_independent_of_valuation():
    company = stock()
    assert company["roic"] == pytest.approx(100 * (30/130 + 30/150 + 30/170) / 3)
    assert company["net_leverage"] == .5
    assert company["vs_200d"] == pytest.approx(-20)
    assert [p["points"] for p in company["quality_parts"]] == [25, 20, 16.7, 15, 10, 7.5]
    assert company["quality"] == 94
    assert company["quality"] == stock(price=10, market_cap=75, pe=None)["quality"]
    assert not company["warnings"]


def test_ev_comparison_excludes_other_share_classes_and_caps_normalized_cash_flow():
    s = stock()
    twin = dict(stock("ABC-B"), cik=s["cik"], ev_ebitda=1000)
    peers = [dict(stock(str(i)), ev_ebitda=i) for i in (8, 10, 14, 16)]
    add_peers([s, twin, *peers])
    assert s["peer_ev_ebitda"] == twin["peer_ev_ebitda"] == 12
    assert s["ev_group"] == "Software"
    assert s["ev_ebitda"] == 8 and s["historical_ev_ebitda"] == 11.5
    assert s["normal_yield"] == pytest.approx(22 / 300 * 100)
    assert s["fair_price"] == pytest.approx(40 * 22 / 300 / .1)
    assert s["safety_margin"] == pytest.approx(100 * (1 - 30 / 22))
    assert s["valuation"] == 83
    assert sum(p["weight"] for p in s["value_parts"]) == 100


def test_no_free_pass_for_missing_provider_data_or_nonpositive_ebitda():
    years = [year(i) for i in range(4)]
    years[1]["tax_rate"] = None
    s = stock(years=years)
    add_peers([s])
    assert s["roic"] is None and s["quality"] is None
    assert s["valuation"] is None and s["peer_ev_ebitda"] is None
    years[-1]["ebit"] = -6
    invalid = stock(years=years)
    assert invalid["net_leverage"] is invalid["ev_ebitda"] is None
    years.pop(2)
    gap = stock(years=years)
    assert gap["normal_yield"] is gap["fair_price"] is gap["quality"] is None


def test_cash_flow_decline_limits_model_and_can_eliminate_a_positive_value():
    years = [year(i) for i in range(4)]
    years[-1].update(net_income=4, fcf=6, operating_income=10, debt=140)
    s = stock(years=years)
    assert s["normal_yield"] == 2
    assert s["fair_price"] == pytest.approx(8)
    assert len(s["warnings"]) == 4
    assert s["quality_parts"][2]["points"] == 0
    years[-1]["fcf"] = -4
    loss = stock(years=years)
    assert loss["normal_yield"] < 0 and loss["fair_price"] is loss["safety_margin"] is None


@pytest.mark.parametrize("sector", ["Financials", "Real Estate"])
def test_excludes_incompatible_sectors(sector):
    company = stock(sector=sector)
    add_peers([company])
    assert company["quality"] is company["valuation"] is company["fair_price"] is None
    assert not company["value_parts"] and not company["quality_parts"]


def test_payment_processors_use_operating_metrics_and_never_bank_peers():
    companies = [dict(stock(str(i), sector="Financials"), industry="Transaction & Payment Processing Services")
                 for i in range(5)]
    banks = [dict(stock(f"B{i}", sector="Financials", pe=1), industry="Banks") for i in range(6)]
    add_peers(companies + banks)
    assert companies[0]["quality"] == 94 and companies[0]["valuation"] is not None
    assert companies[0]["peer_pe"] == 11
    assert all(b["quality"] is b["valuation"] is None for b in banks)
    isolated = dict(stock("NEW", sector="Financials"), industry="Transaction & Payment Processing Services")
    add_peers([isolated] + [dict(bank, cik=bank["symbol"]) for bank in banks])
    assert isolated["peer_pe"] is isolated["peer_ev_ebitda"] is None
