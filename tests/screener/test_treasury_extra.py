"""Offline checks for the optional FedInvest snapshot and Treasury auction extensions."""
from datetime import date, datetime
from unittest.mock import Mock

import pytest

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import bond_prices, bonds

DAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 29, 9, tzinfo=EASTERN)
CUSIP = "912810TK4"
COLUMNS = ("CUSIP", "SECURITY TYPE", "RATE", "MATURITY DATE", "CALL DATE", "BUY", "SELL", "END OF DAY")
LINE = (CUSIP, "MARKET BASED BOND", "3.375%", "08/15/2042", "", "79.140625", "79.093750", "0.000000")


def report(*lines):
    def row(values):
        return "<tr>" + "".join(f"<td>{x}</td>" for x in values) + "</tr>"

    return ('<h2>Prices For: December 28, 2026</h2><table class="data1">'
            + row(COLUMNS) + "".join(row(line) for line in lines) + "</table>")


@pytest.fixture
def feed():
    auction = {
        "cusip": CUSIP, "security_type": "Bond", "auction_date": "2022-08-17", "issue_date": "2022-08-31",
        "maturity_date": "2042-08-15", "int_rate": "3.375", "reopening": "No", "security_term": "20-Year",
        "price_per100": "99.925621", "total_accepted": "16952881200", "callable": "No",
        "int_payment_frequency": "Semi-Annual", "first_int_period": "Normal", "floating_rate": "No",
        "inflation_index_security": "No",
    }
    reopening = dict(auction, reopening="Yes", auction_date="2022-10-19", issue_date="2022-10-31",
                     price_per100="86.599384", original_issue_date="2022-08-31")
    return {"auctions": [reopening, auction], "survey": bond_prices._parse(report(LINE), DAY)}


def metrics(feed):
    return bonds._snapshot(feed, NOW.date())["rows"][0]["metrics"]


def test_dated_survey_sides_units_and_cache(tmp_path, monkeypatch, feed):
    loader = Mock(return_value=feed)
    monkeypatch.setattr(bonds, "load_feeds", loader)
    cache = DiskCache(tmp_path)
    saved = bonds.bond_snapshot(cache, NOW)
    assert saved == bonds.bond_snapshot(cache, NOW)
    assert loader.call_count == 1
    row = saved["rows"][0]
    assert row["price"] is None
    m = row["metrics"]
    assert set(m) - set(bonds.FIELDS) == set(bonds.EXTRA_FIELDS)
    assert m["B913"] == "2026-12-28"
    assert m["B010"] == "2022-08-17" and m["B902"] == "2022-10-19"
    assert m["B001"] == m["B002"] == 79.1875 and m["B003"] == m["B005"] == 79.09375
    assert m["B004"] == pytest.approx(0.11846002)
    assert m["B030"] == m["B034"] == pytest.approx(5.36675641)
    assert m["B029"] == m["B033"] == pytest.approx(5.35642643)
    assert "B019" not in m and "B028" not in m
    assert m["B086"] == "No call" and m["B093"] == 0


def test_treasury_annex_example_reproduces_published_yield():
    # 31 CFR Part 356, Appendix B, II.D. Nov 29, 1985 settlement with 167/181 of a period left.
    settled = date(1985, 11, 29)
    quote = bond_prices.Survey(settled, "Note", date(1995, 11, 15), 9.5, None, 99.730918)
    issue = dict(B901="1985-11-29", B009="Note", B015="1995-11-15", B082=9.5, B104=0, B078="15th")
    values = bond_prices.survey_metrics(quote, issue, True, settled)
    assert values["B030"] == pytest.approx(9.54, abs=0.000001)


def test_final_period_and_zero_yield_floor():
    issue = dict(B901="2024-02-15", B009="Note", B015="2027-02-15", B082=4.0, B104=0, B078="15th")
    settled = date(2026, 11, 15)  # 92 of 184 days left and $1 accrued.

    def priced(mid, bid):
        quote = bond_prices.Survey(settled, "Note", date(2027, 2, 15), 4, mid, bid)
        return bond_prices.survey_metrics(quote, issue, True, settled)

    assert priced(101, 101) == {}
    result = priced(101, 99)
    assert "B001" not in result and result["B030"] == pytest.approx(8.0)


def test_form_uses_own_default_and_checks_result_date(monkeypatch):
    client = Mock()
    context = Mock()
    context.__enter__ = Mock(return_value=client)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(bond_prices.httpx, "Client", Mock(return_value=context))
    form = ('<form id="fromToDate"><input name="priceDate" value="12/28/26">'
            '<input name="submit" value="Show Prices"><input name="session" value="example"></form>')
    client.get.return_value.raise_for_status.return_value.text = form
    client.post.return_value.raise_for_status.return_value.text = report(LINE)
    assert bond_prices.load_survey(NOW.date())[CUSIP].day == DAY
    assert client.post.call_args.kwargs["data"] == dict(priceDate="2026-12-28", submit="Show Prices", session="example")
    with pytest.raises(ValueError, match="window"):
        bond_prices.load_survey(date(2026, 12, 27))
    with pytest.raises(ValueError, match="window"):
        bond_prices.load_survey(date(2027, 1, 20))
    with pytest.raises(ValueError, match="date"):
        bond_prices._parse(report(LINE), NOW.date())


@pytest.mark.parametrize("source,replacement", [
    ("BUY", "SELL"), ("79.140625", "79.000000"), ("79.093750", "NaN"),
    ("79.093750", "0"), ("MARKET BASED BOND", "TIPS"), ("3.375%", "3.375"),
])
def test_malformed_or_unusable_prices_do_not_leak(source, replacement):
    with pytest.raises(ValueError):
        bond_prices._parse(report(LINE).replace(source, replacement), DAY)


def test_duplicate_cusip_dropped_and_zero_midpoint_does_not_generate_offer(feed):
    with pytest.raises(ValueError):
        bond_prices._parse(report(LINE, LINE), DAY)
    feed["survey"] = bond_prices._parse(report(LINE).replace("79.140625", "0.000000"), DAY)
    m = metrics(feed)
    assert m["B003"] > 0 and m["B030"] > 0
    assert not (m.keys() & {"B001", "B002", "B004", "B029", "B033"})


@pytest.mark.parametrize("field,value", [
    ("int_rate", "3.250"), ("maturity_date", "2042-08-31"), ("first_int_period", "Long"),
    ("security_type", "Note"), ("floating_rate", "Yes"), ("inflation_index_security", "Yes"),
    ("callable", ""), ("callable", "Yes"),
])
def test_contract_guards(feed, field, value):
    for event in feed["auctions"]:
        event[field] = value
    m = metrics(feed)
    assert not (m.keys() & {"B001", "B003", "B030", "B034", "B913"})
    if field == "callable":
        assert "B086" not in m and "B093" not in m


def test_outage_preserves_independent_terms_and_next_available_priced_date(feed):
    feed["survey"] = {}
    feed["auctions"][1]["price_per100"] = "null"
    result = bonds._snapshot(feed, NOW.date())
    assert result["partial"] and any("survey prices" in s for s in result["warnings"])
    m = result["rows"][0]["metrics"]
    assert m["B010"] == "2022-10-19" and m["B093"] == 0 and "B913" not in m
