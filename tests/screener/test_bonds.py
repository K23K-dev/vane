"""Treasury source, event, historical valuation and local API regression tests."""
from __future__ import annotations

from collections import Counter
import csv
from datetime import date, datetime, timedelta
from math import expm1, log1p
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.main import create_app
from backend.market.sessions import EASTERN
from backend.screener import api, bond_feeds, bonds
from backend.screener.bond_math import buyback_metrics, coupon_period, frn_metrics

NOW = datetime(2026, 12, 29, 9, tzinfo=EASTERN)
TODAY = NOW.date()
CUSIP = "912810TK4"


def flat_curve(day: date, rate: float = 4) -> dict:
    percent = 100 * 2 * log1p(rate / 200)
    par = {f"SVENPY{n:02d}": str(rate) for n in range(1, 31)}
    return dict(Date=str(day), BETA0=str(percent), BETA1="0", BETA2="0", BETA3="0", TAU1="2", TAU2="3",
                SVENY01=str(percent), SVENY10=str(percent), **par)


@pytest.fixture
def feeds():
    auction = {
        "cusip": CUSIP, "security_type": "Bond", "auction_date": "2022-08-17", "issue_date": "2022-08-31",
        "maturity_date": "2042-08-15", "int_rate": "3.375", "reopening": "No", "security_term": "20-Year",
        "price_per100": "99.925621", "total_accepted": "16952881200", "min_to_issue": "100",
        "multiples_to_issue": "100", "callable": "No", "int_payment_frequency": "Semi-Annual",
        "first_int_period": "Normal", "floating_rate": "No", "inflation_index_security": "No",
    }
    reopening = dict(auction, auction_date="2022-10-19", issue_date="2022-10-31", original_issue_date="2022-08-31",
                     reopening="Yes", security_term="19-Year 10-Month", original_security_term="20-Year",
                     total_accepted="12000010800", price_per100="86.599384", high_yield="4.3950")
    bill = {
        "cusip": "912797WB9", "security_type": "Bill", "auction_date": "2026-12-23", "issue_date": "2026-12-29",
        "maturity_date": "2027-02-11", "reopening": "No", "price_per100": "99.3500", "total_accepted": "200000000",
        "security_term": "6-Week", "high_investment_rate": "4.321", "direct": True,
    }
    balance = {
        "record_date": "2026-11-30", "security_class2_desc": CUSIP,
        "maturity_date": "2042-08-15", "outstanding_amt": "39058.8734",
    }
    operation = {
        "operation_date": "2026-12-22", "operation_start_time_est": "01:40 PM", "settlement_date": "2026-12-23",
        "security_type": "Nominal Coupons", "nbr_issues_accepted": "1", "total_par_amt_accepted": "5600000000.00",
        "results_pdf": "BBR_20261222184000.pdf",
    }
    detail = {
        "operation_date": "2026-12-22", "operation_start_time_est": "01:40 PM", "cusip_nbr": CUSIP,
        "coupon_rate_pct": "3.375", "maturity_date": "2042-08-15", "par_amt_accepted": "5600000000.00",
        "weighted_avg_accepted_price": "79.195",
    }
    return {
        "auctions": [reopening, auction], "recent auctions": [bill],
        "balances": [balance, dict(balance, outstanding_amt="null"), dict(balance, record_date="2026-10-31")],
        "operations": [operation], "buybacks": [detail],
        "curves": {"2026-12-22": flat_curve(date(2026, 12, 22))},
    }


def metrics(feeds, symbol=CUSIP):
    return next(r["metrics"] for r in bonds._snapshot(feeds, TODAY)["rows"] if r["symbol"] == symbol)


def test_treasury_crosswalk():
    path = Path(__file__).resolve().parents[2] / "docs/screener/filters.csv"
    with path.open(encoding="utf-8-sig") as f:
        status = {r["id"]: r["status"] for r in csv.DictReader(f) if r["asset"] == "Bond"}
    assert Counter(status.get(key, "support") for key in bonds.FIELDS) == {"Limited": 51, "Proxy": 4, "support": 13}
    assert all(len(field) == 3 for k, field in bonds.FIELDS.items() if status.get(k) != "Limited")


def test_every_registered_treasury_field_can_be_returned(feeds):
    original = feeds["auctions"][1]
    feeds["auctions"].extend([
        dict(original, cusip="91282CRE3", inflation_index_security="Yes", high_yield="2.65"),
        dict(original, cusip="91282CMJ7", security_type="Note", security_term="2-Year",
             issue_date="2025-01-31", auction_date="2025-01-29", maturity_date="2027-01-31",
             floating_rate="Yes", spread="0.098", int_rate="null", int_payment_frequency="Quarterly"),
    ])
    bill = feeds["recent auctions"][0]
    feeds["recent auctions"].extend([
        dict(bill, issue_date="2026-12-31", maturity_date="2027-04-01", auction_date="2026-12-28",
             security_term="13-Week", high_discnt_rate="4.365"),
        dict(bill, issue_date="2027-01-07", maturity_date="2027-04-08", auction_date="2027-01-04",
             security_term="13-Week", total_accepted=""),
    ])
    rows = bonds._snapshot(feeds, TODAY)["rows"]
    assert {key for row in rows for key in row["metrics"]} == set(bonds.FIELDS)
    for row in rows:
        for key, value in row["metrics"].items():
            unit = bonds.FIELDS[key][0]
            if unit == "date":
                assert date.fromisoformat(value).isoformat() == value
            elif unit == "text":
                assert isinstance(value, str) and value not in ("", "null")
            elif unit == "flag":
                assert value in (0, 1)
            else:
                assert isinstance(value, (int, float))


def test_latest_settled_events_are_deduplicated_and_balance_is_scaled(feeds):
    first = feeds["auctions"][1]
    feeds["auctions"].extend([first, dict(first, cusip="Total", total_accepted="0")])
    feeds["recent auctions"].extend([
        dict(first, issue_date="2026-12-31", reopening="Yes"),
        dict(first, cusip="912797WB0", total_accepted="null"),
        dict(first, cusip="912797WB1", maturity_date=str(TODAY)),
        dict(first, cusip="912797WB2", called_date="2026-12-10"),
    ])
    data = bonds._snapshot(feeds, TODAY)
    assert data["universe_size"] == 2 and not data["partial"]
    assert all(r["price"] is None and r["history"] == [] for r in data["rows"])
    bill, bond = [r["metrics"] for r in data["rows"]]
    assert bill["B009"] == "Bill" and bill["B075"] == 0 and "B082" not in bill
    assert bill["B904"] == 4.321 and "B028" not in bill and bill["B092"] == 0
    assert bond["B901"] == "2022-08-31" and bond["B025"] == "20-Year"
    assert bond["B902"] == "2022-10-19" and bond["B904"] == 4.395
    assert bond["B066"] == 16952881200 and bond["B069"] == 39058873400
    assert bond["B070"] == pytest.approx(230.39666791)
    assert bond["B016"] == 99.925621 and bond["B903"] == 86.599384
    assert bond["B900"] == "2026-11-30" and bond["B909"] == "2027-02-15"


def test_missing_original_auction_leaves_original_metrics_empty(feeds):
    feeds["auctions"].pop()
    data = metrics(feeds)
    assert data["B901"] == "2022-08-31" and "B016" not in data and "B066" not in data
    assert "B028" not in data and data["B019"] == 79.195


def test_ambiguous_balance_and_conflicting_maturity(feeds):
    feeds["balances"].append(dict(feeds["balances"][0], outstanding_amt="33"))
    assert "B069" not in metrics(feeds) and "B070" not in metrics(feeds)
    feeds["auctions"][0]["maturity_date"] = "2042-08-16"
    data = bonds._snapshot(feeds, TODAY)
    assert len(data["rows"]) == 1 and data["partial"]


@pytest.mark.parametrize("changes", [
    {"int_rate": "3.75"}, {"original_issue_date": "2022-08-01"}, {"inflation_index_security": "Yes"},
])
def test_reopenings_cannot_redefine_the_contract(feeds, changes):
    feeds["auctions"][0].update(changes)
    data = bonds._snapshot(feeds, TODAY)
    assert data["partial"] and all(row["symbol"] != CUSIP for row in data["rows"])


def test_retirement_on_reopening_also_removes_the_original(feeds):
    feeds["auctions"][0]["called_date"] = str(TODAY)
    assert all(r["symbol"] != CUSIP for r in bonds._snapshot(feeds, TODAY)["rows"])


def test_original_and_reopened_auctions_keep_their_actual_yields(feeds):
    for row in feeds["auctions"]:
        row["inflation_index_security"] = "Yes"
    tips = metrics(feeds)
    assert tips["B009"] == "TIPS" and tips["B092"] == 1
    assert "B026" not in tips and "B019" not in tips and "B904" not in tips and "B091" not in tips
    assert tips["B912"] == 4.395 and tips["B082"] == 3.375 and "B070" not in tips


def test_dated_912810tk4_price_reconciles_to_historical_yield_and_dv01(feeds):
    data = metrics(feeds)
    assert data["B905"] == "2026-12-22" and data["B906"] == "2026-12-23"
    assert data["B019"] == data["B020"] == 79.195 and data["B026"] == 5600000000
    assert data["B008"] == pytest.approx(4.26163268)
    assert data["B071"] == pytest.approx(1.6875 * 130 / 184)
    assert data["B911"] == pytest.approx(80.387255, abs=1e-6)
    assert data["B028"] == data["B032"] == pytest.approx(5.3549, abs=1e-4)
    assert data["B036"] == pytest.approx(.090869, abs=1e-6)
    assert data["B035"] == pytest.approx(160.65874)
    assert data["B039"] == pytest.approx(11.606512)
    assert data["B040"] == pytest.approx(11.303857)


@pytest.mark.parametrize(("table", "patch"), [
    ("operations", {"nbr_issues_accepted": "2"}), ("operations", {"results_pdf": "null"}),
    ("operations", {"operation_start_time_est": "02:40 PM"}), ("operations", {"security_type": "TIPS"}),
    ("operations", {"settlement_date": "2026-12-31"}), ("operations", {"total_par_amt_accepted": "100"}),
    ("buybacks", {"coupon_rate_pct": "3"}), ("buybacks", {"par_amt_accepted": "0"}),
    ("buybacks", {"weighted_avg_accepted_price": "NaN"}), ("buybacks", {"maturity_date": "2050-12-15"}),
])
def test_unverified_or_rejected_operations_do_not_produce_a_quote(feeds, table, patch):
    feeds[table][0].update(patch)
    data = metrics(feeds)
    assert not {"B019", "B028", "B035", "B037", "B905"}.intersection(data)
    assert data["B903"] == 86.599384


def test_latest_buyback_date_moves_yields_but_never_borrows_a_curve(feeds):
    for table in ("operations", "buybacks"):
        feeds[table].append(dict(feeds[table][0], operation_date="2026-12-28", settlement_date="2026-12-29"))
    data = metrics(feeds)
    assert data["B905"] == "2026-12-28"
    assert "B028" in data and "B037" not in data and "B041" not in data and "B038" not in data


@pytest.mark.parametrize("rate", (0.0, 3.0, 4.0, 5.0))
def test_fitted_flat_curve_spreads_match_closed_form(rate):
    mat, settle = date(2036, 2, 15), date(2026, 2, 15)
    curve = flat_curve(settle, rate)
    values = buyback_metrics(100, 4, mat, settle, settle, curve)
    assert values["B028"] == pytest.approx(4)
    assert values["B037"] == pytest.approx(20_000 * (log1p(.02) - log1p(rate / 200)), abs=1e-8)
    assert values["B038"] == pytest.approx(100 * (4 - rate), abs=1e-8)
    assert values["B041"] == pytest.approx(10_000 * (expm1(2*log1p(.02)) - expm1(2*log1p(rate / 200))), abs=1e-8)
    for damaged in ({"TAU1": "NaN"}, {"SVENY10": "99"}, {"BETA1": "NA"}, {"Date": "2026-02-14"}):
        bad = buyback_metrics(100, 4, mat, settle, settle, {**curve, **damaged})
        assert "B037" not in bad and bad["B028"] == pytest.approx(4)


def test_end_of_month_schedule_and_exact_coupon_day():
    assert coupon_period(date(2028, 8, 31), date(2028, 2, 28)) == (date(2027, 8, 31), date(2028, 2, 29), 2)
    assert coupon_period(date(2028, 8, 31), date(2028, 2, 29)) == (date(2028, 2, 29), date(2028, 8, 31), 1)
    with pytest.raises(ValueError):
        coupon_period(TODAY, TODAY)
    assert buyback_metrics(0, 4.5, TODAY, TODAY, TODAY, None) == {}


def test_frn_actual_360_uses_recent_auction_before_it_settles(feeds):
    for row in feeds["auctions"]:
        row.update(floating_rate="Yes", int_rate="null", maturity_date="2027-01-31", spread="0.098")
    feeds["recent auctions"].append(dict(
        feeds["recent auctions"][0], issue_date="2026-12-31", maturity_date="2027-04-01",
        auction_date="2026-12-28", high_discnt_rate="4.365", security_term="13-Week",
    ))
    values = metrics(feeds)
    assert values["B009"] == "FRN" and values["B075"] == 4 and "B028" not in values
    assert values["B082"] == pytest.approx(4.365 / (1 - .04365 * 91/360) + .098)
    assert values["B910"] == "2026-12-28" and "B077" not in values


def test_frn_weekend_and_holiday_lockout_and_floor():
    bills = {date(2026, 12, 14): -.20, date(2026, 12, 21): 4.1, date(2026, 12, 28): 4.2}
    mat = date(2028, 1, 31)
    # The two NY Fed days before Mon Dec 28 exclude the weekend and Christmas.
    issues = {date(2026, 12, 28)}
    bills[date(2026, 12, 22)] = 4.15
    assert frn_metrics(date(2026, 12, 20), mat, .05, issues, bills)["B082"] == 0
    during = frn_metrics(date(2026, 12, 24), mat, .05, issues, bills)
    assert during["B077"] == "2026-12-28" and during["B082"] == pytest.approx(4.15)
    after = frn_metrics(date(2026, 12, 28), mat, .05, issues, bills)
    assert after["B077"] == "2026-12-29" and after["B082"] == pytest.approx(4.2)
    assert "B082" not in frn_metrics(date(2027, 1, 15), mat, .05, issues, bills)


def test_fiscal_pages_require_complete_counts(monkeypatch):
    client = Mock()
    monkeypatch.setattr(bond_feeds.market_client, "get", lambda: client)
    page = {"meta": {"total-count": 2, "total-pages": 2}, "data": [{"a": 2}]}
    client.get.return_value.raise_for_status.return_value.json.side_effect = [
        page, dict(page, data=[{"a": 3}]), page, dict(page, data=[]),
    ]
    assert bond_feeds._fiscal("test", "sample", "asc") == [{"a": 2}, {"a": 3}]
    with pytest.raises(ValueError, match="Incomplete"):
        bond_feeds._fiscal("test", "sample", "asc")


def test_direct_normalizes_auction_date_and_excludes_future_announcements(monkeypatch):
    data = {
        "cusip": CUSIP, "securityType": "Bill", "announcementDate": "2026-12-29T00:00:00",
        "competitiveAuctionCloseDate": "2027-01-04T00:00:00", "issueDate": "2027-01-07T00:00:00",
        "maturityDate": "2027-04-08T00:00:00", "securityTerm": "13-Week",
    }
    client = Mock()
    monkeypatch.setattr(bond_feeds.market_client, "get", lambda: client)
    client.get.return_value.raise_for_status.return_value.json.return_value = [
        data, dict(data, announcementDate="2026-12-30T00:00:00"),
    ]
    [result] = bond_feeds._direct(TODAY)
    assert result["auction_date"] == "2027-01-04" and result["security_type"] == "Bill"
    events, bills, _ = bonds._auctions([result], TODAY)
    assert not events and bills == {date(2027, 1, 4): None}


def test_curve_range_requests_validate_etag_and_dates(monkeypatch):
    client = Mock()
    monkeypatch.setattr(bond_feeds.market_client, "get", lambda: client)
    first, last = 'Data\nDate,BETA0,BETA1\n', 'partial\n2026-12-28,4.4,.1\n2027-01-01,5.4,.1\n'

    def response(body, version):
        return httpx.Response(206, request=httpx.Request("GET", bond_feeds._CURVE),
                              text=body, headers={"ETag": version})

    client.get.side_effect = [response(first, "1"), response(last, "1"), response(first, "1"), response(last, "2")]
    assert bond_feeds._curves(TODAY) == {"2026-12-28": {"Date": "2026-12-28", "BETA0": "4.4", "BETA1": ".1"}}
    with pytest.raises(ValueError, match="changed"):
        bond_feeds._curves(TODAY)


def test_outage_returns_last_good_dated_snapshot_and_never_overwrites_it(tmp_path, monkeypatch, feeds):
    cache = DiskCache(tmp_path)
    loader = Mock(side_effect=[{}, feeds, {**feeds, "curves": {}}, {}, {}])
    monkeypatch.setattr(bonds, "load_feeds", loader)
    with pytest.raises(HTTPException) as exc:
        bonds.bond_snapshot(cache, NOW)
    assert exc.value.status_code == 502
    good = bonds.bond_snapshot(cache, NOW)
    assert not good["partial"] and not good["stale"]
    assert bonds.bond_snapshot(cache, NOW) == good and loader.call_count == 2
    stale = bonds.bond_snapshot(cache, NOW, refresh=True)
    assert stale["rows"] == good["rows"] and stale["stale"] and stale["warnings"]
    assert bonds.bond_snapshot(cache, NOW, True)["stale"]
    assert bonds.bond_snapshot(cache, NOW + timedelta(days=1)) == {**good, "stale": True}


def test_missing_secondary_source_returns_useful_partial_snapshot(tmp_path, monkeypatch, feeds):
    del feeds["operations"]
    monkeypatch.setattr(bonds, "load_feeds", lambda day: feeds)
    snap = bonds.bond_snapshot(DiskCache(tmp_path), NOW)
    assert snap["partial"] and not snap["stale"]
    assert any("operations" in text for text in snap["warnings"])
    assert all("B019" not in r["metrics"] for r in snap["rows"])


def test_empty_historical_universe_not_replaced_by_recent_subset(feeds):
    del feeds["auctions"]
    with pytest.raises(ValueError, match="history"):
        bonds._snapshot(feeds, TODAY)


def test_local_bond_router(tmp_path, monkeypatch, feeds):
    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.delenv("VANE_HOSTED", raising=False)
    monkeypatch.setattr(bonds, "load_feeds", lambda today: feeds)
    monkeypatch.setattr(api, "datetime", Mock(now=Mock(return_value=NOW)))
    with TestClient(create_app(web_dist=tmp_path)) as client:
        response = client.get("/api/screener?asset=bond")
        assert response.status_code == 200
        data = response.json()
        assert data["asset"] == "bond" and data["rows"][1]["symbol"] == CUSIP
        assert data["as_of"] == "2026-12-29" and data["dates"] == []
        assert client.get("/api/screener?asset=bond&symbols=AAPL").status_code == 422
