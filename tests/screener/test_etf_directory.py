"""The ETF directory's reference layer reads no live profiles or filings."""
from datetime import date
from math import inf, nan

import pytest

from backend.screener.cfi import ETF
from backend.screener.etf_directory import KEYS, _REVIEWED, etf_reference
from backend.screener.fund_mandates import _FAMILIES
from backend.screener.offering import _US_FUNDS

DAY = "2026-12-28"


def test_reviewed_product_and_field_coverage(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Directory classification must not fetch a profile or check stock splits")

    monkeypatch.setattr("httpx.Client.request", unexpected)
    monkeypatch.setattr("backend.screener.offering._extra_splits", unexpected)
    pairs = [(symbol, venue) for venue, symbols in _REVIEWED.items() for symbol in symbols.split()]
    all_families = [symbol for symbols in _FAMILIES.values() for symbol in symbols.split()]
    assert len(pairs) == len(all_families) == len(_US_FUNDS)
    assert {s for s, _ in pairs} == set(all_families) == set(_US_FUNDS)
    rows = {s: etf_reference(s, v, None, DAY) for s, v in pairs}
    assert isinstance(KEYS, frozenset)
    assert {key for row in rows.values() for key in row} == KEYS
    assert all(None not in row.values() and row["E006"] == "United States" for row in rows.values())
    assert {s for s, row in rows.items() if "E004" in row} == set(ETF)
    assert all(rows[s]["E007"] == venue and rows[s]["E013"] == 1 for s, venue in pairs)


@pytest.mark.parametrize("exchange", ["NYSE", "NYSE Arca", "NYSE American", "NASDAQ", "Cboe BZX", "IEX", "NYSE Texas", "TXSE"])
def test_verified_venue_does_not_imply_class_or_domicile(exchange):
    fields = {"E007": exchange, "E013": 1}
    for missing in (None, 0, -1, True, inf, nan):
        assert etf_reference("TEST", exchange, missing, DAY) == fields
    assert etf_reference("TEST", exchange, 50, DAY) == {**fields, "E015": "USD"}


def test_exact_ticker_and_venue_only():
    for symbol, exchange in (("SPY", "NASDAQ"), ("SPY.B", "NYSE Arca"), ("spy", "NYSE Arca"), ("SGOV", "NYSE Arca")):
        assert etf_reference(symbol, exchange, 10, DAY) == {"E007": exchange, "E013": 1, "E015": "USD"}
    assert not etf_reference("SPY", "Toronto", 10, DAY)
    assert not etf_reference("", "NYSE Arca", None, DAY)


def test_product_specific_terms_and_independent_result_objects():
    spy = etf_reference("SPY", "NYSE Arca", 300, DAY)
    assert spy["E002"] == "SPDR" and spy["E010"] == "S&P 500" and spy["E004"] == "CEOGEU"
    spy.clear()
    assert etf_reference("SPY", "NYSE Arca", 300, DAY)["E006"] == "United States"
    assert etf_reference("SH", "NYSE Arca", None, DAY)["E101"] == 0
    assert etf_reference("SQQQ", "NASDAQ", None, DAY)["E102"] == -3
    assert etf_reference("HEFA", "Cboe BZX", None, DAY)["E098"] == 1
    assert etf_reference("EFA", "NYSE Arca", None, DAY)["E098"] == 0
    assert "E010" not in etf_reference("JEPI", "NYSE Arca", None, DAY)


def test_dates_and_provider_venue_translation():
    def ref(day):
        return etf_reference("TLT", "NASDAQ", None, day)

    assert ref(date(2026, 12, 28)) == ref(DAY)
    assert ref(DAY)["E004"] == "CEOJLS" and ref(DAY)["E007"] == "NASDAQ"
    assert "E004" not in ref("2026-12-27") and "E004" not in ref("2027-04-01")
    assert "E016" not in ref("2026-02-28")
    assert ref("2026-03-01")["E016"] == "1099-DIV"
    assert ref(DAY)["E017"] == 0
    assert not {"E004", "E016", "E017"} & ref("bad date").keys()
