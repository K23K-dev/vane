"""Offline tests using deliberately synthetic holdings, no issuer files in the repo."""
from datetime import datetime, timedelta
from unittest.mock import Mock
from xml.sax.saxutils import escape

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.main import create_app
from backend.market.sessions import EASTERN
from backend.screener import api, corporates, credit

NOW = datetime(2026, 12, 29, 9, tzinfo=EASTERN)
TODAY = NOW.date()
POSITION = {
    "Asset Class": "Fixed Income", "Name": "Example Test Co", "Sector": "Technology", "Currency": "USD",
    "Market Currency": "USD", "Location": "United States", "Price": "97.90", "Coupon (%)": "4.75",
    "Maturity": "Aug 15, 2031", "Weight (%)": "100", "Effective Date": "Aug 15, 2021",
    "Market Value": "1,000,100", "Par Value": "1,000,000", "Mod. Duration": "3.4", "Duration": "3.2",
    "YTM (%)": "5.32", "Yield to Worst (%)": "5.23",
}


def sheet(*rows, fund="LQD", as_of="Dec 28, 2026"):
    return [
        ["date"], [corporates._PRODUCTS[fund][1]], ["Fund Holdings as of", as_of], list(POSITION),
        *[[item[key] for key in POSITION] for item in (rows or [POSITION])],
    ]


def document(fund="LQD", as_of="Dec 28, 2026"):
    rows = "".join(
        "<ss:Row>" + "".join("<ss:Cell><ss:Data>" + escape(s) + "</ss:Data></ss:Cell>" for s in row) + "</ss:Row>"
        for row in sheet(fund=fund, as_of=as_of)
    )
    return (
        '<?xml version="1.0"?><ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        '<ss:Worksheet ss:Name="Holdings"><ss:Table>' + rows + '</ss:Table></ss:Worksheet></ss:Workbook>'
    ).encode()


def test_same_identity_after_repricing_and_distinct_effective_dates():
    first = {**POSITION, "Weight (%)": "45"}
    other = {**POSITION, "Weight (%)": "55", "Effective Date": "Jul 15, 2022"}
    data = corporates._snapshot(sheet(first, other), TODAY, "LQD")
    a, b = data["rows"]
    assert a["symbol"] != b["symbol"] and a["symbol"].startswith("L") and len(a["symbol"]) == 9
    assert a["price"] is None and a["history"] == []
    values = a["metrics"]
    assert set(values) == set(corporates.FIELDS) | {"B011", "B013", "B015", "B082", "B907"}
    assert values["B921"] == 97.9 and values["B922"] == 5.32 and values["B923"] == 5.23
    assert values["B920"] == "2026-12-28" and values["B933"] == "2021-08-15"
    assert values["B929"] == 1000100 and values["B930"] == 1000000 and values["B928"] == 45
    assert values["B060"] == "Technology" and values["B931"] == "LQD"
    repriced = corporates._snapshot(sheet({**POSITION, "Price": "88.5"}), TODAY, "LQD")
    assert repriced["rows"][0]["symbol"] == a["symbol"]


def test_cash_and_equity_excluded_and_missing_yields_stay_missing():
    rows = sheet(
        {**POSITION, "Weight (%)": "98", "YTM (%)": "--", "Yield to Worst (%)": "--", "Mod. Duration": "0"},
        {**POSITION, "Weight (%)": "1", "Asset Class": "Cash"},
        {**POSITION, "Weight (%)": "1", "Asset Class": "Equity"},
    )
    data = corporates._snapshot(rows, TODAY, "LQD")
    assert data["universe_size"] == 1
    [record] = data["rows"]
    assert {"B922", "B923", "B924"}.isdisjoint(record["metrics"])
    assert record["metrics"]["B925"] == 3.2


def test_ambiguous_positions_and_matured_lines_are_omitted():
    portfolio = [{**POSITION, "Name": f"Issue {i}", "Weight (%)": "1"} for i in range(100)]
    portfolio[3] = portfolio[2]
    portfolio[4]["Maturity"] = "Dec 28, 2026"
    portfolio[5]["Price"] = "0"
    portfolio[6]["Market Currency"] = "EUR"
    result = corporates._snapshot(sheet(*portfolio), TODAY, "LQD")
    assert result["partial"] and "5 of 100" in result["warnings"][0]
    assert len(result["rows"]) == 95 and all(r["name"] != "Issue 2" for r in result["rows"])


@pytest.mark.parametrize("bad", [
    sheet(fund="HYG"), sheet(as_of="Dec 30, 2026"), sheet(as_of="Dec 01, 2026"),
    sheet({**POSITION, "Weight (%)": "35"}), sheet({**POSITION, "Price": "nan"}),
    sheet({**POSITION, "Maturity": "--"}), sheet({**POSITION, "Effective Date": "Dec 30, 2026"}),
])
def test_wrong_identity_vintage_or_coverage_rejected(bad):
    with pytest.raises(ValueError):
        corporates._snapshot(bad, TODAY, "LQD")


@pytest.mark.parametrize("bad", [b"<html>error</html>", b'<?xml version="1.0"?><!DOCTYPE db>', b"\0"])
def test_non_workbooks_rejected(bad):
    with pytest.raises(ValueError):
        corporates._holdings(bad)


def test_cache_isolated_by_fund_and_refresh_cannot_regress(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    download = Mock(side_effect=[document(), document("HYG"), document(as_of="Dec 27, 2026"), b"oops"])
    monkeypatch.setattr(corporates, "_download", download)
    lqd = corporates.corporate_snapshot(cache, NOW)
    hyg = corporates.corporate_snapshot(cache, NOW, False, "HYG")
    assert hyg["scope"] == "HYG" and hyg["rows"][0]["symbol"].startswith("H")
    assert corporates.corporate_snapshot(cache, NOW) == lqd
    assert download.call_count == 2
    assert corporates.corporate_snapshot(cache, NOW, True) == {**lqd, "stale": True}
    assert corporates.corporate_snapshot(cache, NOW + timedelta(days=1), True, "HYG") == {**hyg, "stale": True}


def test_unknown_fund_and_cold_outage(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(corporates, "_download", lambda product: b"down")
    with pytest.raises(HTTPException) as exc:
        corporates.corporate_snapshot(cache, NOW, False, "other")
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        corporates.corporate_snapshot(cache, NOW)
    assert exc.value.status_code == 502


@pytest.mark.parametrize("fund", ["LQD", "HYG"])
def test_fund_route_isolated_from_treasuries_equities_and_ratings(monkeypatch, tmp_path, fund):
    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.delenv("VANE_HOSTED", raising=False)
    monkeypatch.setattr(api, "datetime", Mock(now=Mock(return_value=NOW)))
    monkeypatch.setattr(corporates, "_download", lambda product: document(fund))
    monkeypatch.setattr(credit, "add_credit", Mock(side_effect=AssertionError("Unexpected rating lookup")))
    with TestClient(create_app(web_dist=tmp_path)) as client:
        reply = client.get(f"/api/screener?asset=bond&fund={fund}")
        assert reply.status_code == 200 and reply.json()["scope"] == fund
        credit.add_credit.assert_not_called()
        assert client.get("/api/screener?asset=etf&fund=LQD").status_code == 422
        assert client.get("/api/screener?asset=bond&fund=BAD").status_code == 422
