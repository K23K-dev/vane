"""Scheduled Treasury publication, with no local-only source dependencies."""
from datetime import UTC, datetime

import pytest

from backend.screener import bond_feeds
from backend.screener.hosted_treasuries import treasury_snapshot

NOW = datetime(2026, 12, 31, 1, tzinfo=UTC)  # December 30 Eastern


@pytest.fixture
def auctions(monkeypatch):
    base = {
        "cusip": "912000001", "security_type": "Note", "security_term": "10-Year",
        "announcemt_date": "2026-12-01", "comp_auction_close_date": "2026-12-09",
        "issue_date": "2026-12-15", "maturity_date": "2036-12-15",
        "floating_rate": "No", "inflation_protected": "No", "callable": "No",
        "reopening": "No", "int_rate": "4.25", "high_yield": "4.30",
        "grand_total_par_awarded": "5000000000", "high_price": "99.52",
        "min_to_issue_amt": "100", "multiples_to_issue_amt": "100",
        "first_int_payment_length": "Normal", "int_payment_frequency": "Semi-Annual",
    }
    rows = [dict(base, cusip=f"912{i:06}") for i in range(1, 351)]
    rows[1].update(security_type="Bond", security_term="20-Year", maturity_date="2046-12-15")
    rows[2].update(inflation_protected="Yes", high_yield="2.1")
    rows[3].update(floating_rate="Yes", spread="0.1", int_rate="null",
                   int_payment_frequency="Quarterly", maturity_date="2028-12-31")
    rows[4].update(security_type="Bill", security_term="13-Week", floating_rate="null",
                   inflation_protected="null", investment_rate="4.35", high_rate="4.25",
                   comp_auction_close_date="2026-12-21", issue_date="2026-12-24", maturity_date="2027-03-25")
    rows.extend([
        dict(rows[4], cusip="912000351", announcemt_date="2026-12-30", comp_auction_close_date="2027-01-04",
             issue_date="2027-01-07", maturity_date="2027-04-08", grand_total_par_awarded="null"),
        dict(rows[4], cusip="912000352", announcemt_date="2026-12-31", comp_auction_close_date="2027-01-01",
             issue_date="2027-01-04", maturity_date="2027-04-05", grand_total_par_awarded="null"),
    ])

    def fiscal(path, filters, sort, fields=""):
        if path == "accounting/od/treasury_securities_auctions_v2":
            assert filters == "maturity_date:gt:2026-12-30,announcemt_date:lte:2026-12-30"
            assert "grand_total_par_awarded" in fields and "comp_auction_close_date" in fields
            return rows
        if path == "debt/mspd/mspd_table_3_market":
            return [{"record_date": "2026-12-29", "security_class2_desc": "912000001",
                     "maturity_date": "2036-12-15", "outstanding_amt": "5000"}]
        if path in {"accounting/od/buybacks_operations", "accounting/od/buybacks_security_details"}:
            return []
        pytest.fail(f"Unexpected Fiscal Data source {path}")

    monkeypatch.setattr(bond_feeds, "_fiscal", fiscal)
    monkeypatch.setattr(bond_feeds, "_curves", lambda day: {})
    monkeypatch.setattr(bond_feeds, "load_feeds", lambda day: pytest.fail("Local sources requested"))
    monkeypatch.setattr(bond_feeds, "_direct", lambda day: pytest.fail("TreasuryDirect requested"))
    return rows


def test_dated_fiscal_data_without_local_supplements(auctions):
    result = treasury_snapshot(NOW)
    assert result["source"] == "fiscal-data" and result["as_of"] == "2026-12-30"
    assert result["asset"] == "bond" and result["universe_size"] == len(result["rows"]) == 350
    assert result["partial"] and result["warnings"] == ["Unavailable Treasury data · operations, buybacks, curves."]
    metrics = {row["symbol"]: row["metrics"] for row in result["rows"]}
    assert all(m["B024"] == "Fiscal Data" and m["B015"] > result["as_of"] for m in metrics.values())
    assert all("B913" not in m and "B007" not in m for m in metrics.values())
    note = metrics["912000001"]
    assert note["B010"] == "2026-12-09" and note["B086"] == "No call" and note["B093"] == 0
    assert note["B903"] == 99.52 and note["B066"] == note["B069"] == 5_000_000_000
    assert metrics["912000003"]["B912"] == 2.1
    assert metrics["912000004"]["B077"] == "2027-01-05"
    assert metrics["912000004"]["B910"] == "2026-12-21"
    assert metrics["912000005"]["B904"] == 4.35
    assert "912000351" not in metrics and "912000352" not in metrics


@pytest.mark.parametrize("problem", ["truncated", "class missing", "stale", "empty"])
def test_rejects_unusable_auction_history(auctions, problem):
    if problem == "truncated":
        del auctions[50:100]
    elif problem == "class missing":
        auctions[2]["inflation_protected"] = "No"
    elif problem == "stale":
        auctions[4]["comp_auction_close_date"] = "2026-12-17"
    else:
        auctions.clear()
    with pytest.raises(ValueError, match="Stale|Incomplete|Missing"):
        treasury_snapshot(NOW)


@pytest.mark.parametrize("source", ["survey", "recent auctions"])
def test_rejects_local_supplements(monkeypatch, auctions, source):
    monkeypatch.setattr(bond_feeds, "load_treasury_tables", lambda day, jobs: {
        "auctions": jobs["auctions"](), source: {},
    })
    with pytest.raises(ValueError, match="Local Treasury supplements"):
        treasury_snapshot(NOW)
