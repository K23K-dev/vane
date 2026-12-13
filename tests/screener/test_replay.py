import pandas as pd
import pytest

from scripts.screen_replay import basis_price, observe, passes_quality


def test_price_basis_reverses_future_corporate_actions_without_inflating_shares():
    prices = pd.DataFrame({"Close": [10, 11]}, index=["2018-12-31", "2021-01-01"])
    actions = {"2019-06-03": 2, "2020-05-01": 1.05, "2022-05-01": 3}
    splits = {"2019-06-03": 2, "2022-05-01": 3}
    assert basis_price(prices, actions, splits, "2018-12-31", "2021-01-01") == pytest.approx(31.5)
    assert basis_price(prices, actions, splits, "2021-01-01", "2021-01-01") == 33


def test_screen_uses_only_known_statements_and_lagged_prices():
    annual = [
        dict(year=y, end=f"{y}-12-31", filed=f"{y+1}-02-15", shares=1e9, debt=1e9, equity=4e9,
             cash=2e9, ebitda=3e9, tax_rate=.2, invested_capital=5e9, net_income=1e9 * 1.1**i,
             fcf=2e9, revenue=10e9, operating_income=2e9)
        for i, y in enumerate(range(2015, 2020))
    ]
    prices = pd.DataFrame({"Close": [15, 20, 25, 30, 40, 999], "Stock Splits": 0},
                          index=[y["end"] for y in annual[:4]] + ["2019-06-28", "2019-07-01"])
    company = observe("TXN", annual, prices, "2019-06-28")
    assert company["market_cap"] == 40e9
    assert company["historical_ev_ebitda"] == pytest.approx((22.5 - 1) / 3)
    assert company["annual"][-1]["year"] == 2018
    assert passes_quality(company)
    assert not passes_quality(dict(company, net_leverage=2.01))
