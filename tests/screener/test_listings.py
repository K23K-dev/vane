"""Directory classification, snapshot integrity and cache behavior without network calls."""
from datetime import datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import listings

NOW = datetime(2026, 12, 29, 4, tzinfo=EASTERN)
STAMP = "1229202603:01"
HEADERS = {
    "NASDAQ": "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares",
    "NYSE": "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol",
}


def file(venue, *records, stamp=STAMP):
    # The live otherlisted.txt trailer has one separator fewer than its header.
    trailer = "File Creation Time: " + stamp + "|" * (7 if venue == "NASDAQ" else 6)
    return "\r\n".join([HEADERS[venue], *records, trailer, ""])


def nasdaq(symbol, title="Common Stock", status="N"):
    return f"{symbol}|Company - {title}|S|N|{status}|100|N|N"


def nyse(symbol, title="Common Stock", cqs=None, market="N"):
    return f"{symbol}|{title}|{market}|{cqs or symbol}|N|100|N|{symbol}"


QQQ = "QQQ|Index Fund|Q|N|N|100|Y|N"
SPY = "SPY|S&P 500 ETF Trust|P|SPY|Y|100|N|SPY"


def test_etf_flag_all_venues_without_classifying_by_share_title():
    venues = {"P": "NYSE Arca", "A": "NYSE American", "Z": "Cboe BZX", "M": "NYSE Texas",
              "F": "TXSE", "N": "NYSE", "V": "IEX"}
    text = file(
        "NYSE", *(f"F{code}|Common Shares of Beneficial Interest|{code}|F{code}|Y|100|N|F{code}" for code in venues),
        nyse("OTHER", "Common Stock"), "TEST|ETF|P|TEST|Y|100|Y|TEST",
    )
    stamp, _, rows = listings._parse(text, "NYSE")
    assert {r["symbol"][1:]: r["exchange"] for r in rows} == venues
    assert stamp == NOW.replace(hour=3, minute=1)


def test_etf_products_exclude_explicit_notes_and_keep_etn_as_underlying_ticker():
    text = file(
        "NASDAQ", QQQ, "GLDI|Gold Covered Call ETNs|Q|N|N|100|Y|N",
        "DEBT|Exchange-Traded Note|Q|N|N|100|Y|N", "TEST|Test ETF|Q|Y|N|100|Y|N",
        "ETNG|Leverage Shares 2X Long ETN Daily ETF|Q|N|N|100|Y|N",
        "UFIV|US Treasury 5 Year Note ETF|Q|N|N|100|Y|N", nasdaq("AAA"),
    )
    _, _, rows = listings._parse(text, "NASDAQ")
    assert [r["symbol"] for r in rows] == ["QQQ", "ETNG", "UFIV"]


def test_nasdaq_all_share_classes_and_financial_statuses_without_suffix_guessing():
    text = file(
        "NASDAQ", nasdaq("A", "Class A Ordinary Shares", "D"), nasdaq("DOUBLEW", "Class C-1 ADS", "E"),
        nasdaq("123AB", "Common Stock When Issued", "H"), nasdaq("XYZPR", "Trust Preferred Securities"),
        nasdaq("LONGNAME", "Closed End Fund"), nasdaq("REIT", "Real Estate Investment Trust"),
        "ABC|Bond Industry - Common Stock|Q|N|N|10|N|N",
        "TEST|Test Company|S|Y|N|100|N|N", "ETF|Index Fund|S|N|N|100|Y|N",
        "ETMF|Managed fund|S|N|N|100|N|Y",
    )
    stamp, rows, _ = listings._parse("\ufeff" + text, "NASDAQ")
    assert stamp == NOW.replace(hour=3, minute=1)
    assert [r["symbol"] for r in rows] == ["A", "DOUBLEW", "123AB", "XYZPR", "LONGNAME", "REIT", "ABC"]
    assert all(r["symbol"] == r["listed_symbol"] and r["exchange"] == "NASDAQ" for r in rows)


def test_nyse_market_code_and_act_cqs_distinguish_class_preferred_and_when_issued():
    text = file(
        "NYSE", nyse("BRK.B"), nyse("ABC.A"), nyse("ABC$A", "Series A Preferred", "ABCpA"),
        nyse("ZZ$", "Depositary shares", "ZZp"), nyse("MKC.V"), nyse("KBR.V", "Common Stock When-Issued", "KBRw"),
        nyse("NEW.Z", "When Distributed", "NEW.WD"),
        nyse("NE.A", "Tranche 2", "NE.WS.A"), nyse("ABC.R", "Contingent", "ABCr"),
        nyse("XYZ.U", "Offering"), "FUND|Index Fund|N|FUND|Y|100|N|FUND", "TEST|Testing|N|TEST|N|100|Y|TEST",
        *(nyse("OTHER" + letter, market=letter) for letter in "APZVFM"),
    )
    _, rows, _ = listings._parse(text, "NYSE")
    assert [(r["listed_symbol"], r["symbol"]) for r in rows] == [
        ("BRK.B", "BRK-B"), ("ABC.A", "ABC-A"), ("ABC$A", "ABC-PA"), ("ZZ$", "ZZ-P"),
        ("MKC.V", "MKC-V"), ("KBR.V", "KBR-WI"), ("NEW.Z", "NEW-WD"),
    ]


@pytest.mark.parametrize("name", [
    "Municipal Bond Fund Common Shares", "Fixed Income Fund Inc.", "Common Units Representing Limited Partner Interests",
    "Class A Preferred Limited Partnership Units", "Investment Trust Units", "Units of Beneficial Interest",
    "American Depositary Shares each representing the right to receive Class A shares",
    "American Depositary Shares representing 10 Units (each Unit consists of 2 shares)",
    "American Depositary Receipts", "Business Development Company", "Common Stock", "9% Convertible Preferred Stock",
])
def test_keeps_equities_and_equity_ownership_units(name):
    assert listings._equity(name, "ABC")


@pytest.mark.parametrize("name", [
    "Series A Warrants", "Warrant to buy preferred stock", "Rights", "Contingent Value Rights",
    "Unit", "Units, each consisting of one share and a warrant", "Corporate Units", "Tangible Equity Unit",
    "7.1% Notes Due 2051", "Junior subordinated debenture", "First Mortgage Bonds, Series Due 2066",
    "Synthetic Fixed-Income Securities Inc", "Structured Products 8% CorTS", "PPlus Tr GSC-2 Tr Ctf Fltg Rate",
    "Leveraged ETN", "Comcast Holdings ZONES",
])
def test_excludes_other_instruments(name):
    assert not listings._equity(name, "ABC")


def test_reviewed_tva_debt_exception_requires_the_issuer_and_symbol():
    assert not listings._equity("Tennessee Valley Authority Common Stock", "TVC")
    assert not listings._equity("Tennessee Valley Authority", "TVE")
    assert listings._equity("Another Company Common Stock", "TVC")


@pytest.mark.parametrize("bad", [
    "", "<html>unavailable</html>", file("NASDAQ", nasdaq("ABC")).split("File Creation")[0],
    file("NASDAQ", nasdaq("ABC"), stamp="0229202603:01"), file("NASDAQ", "ABC|short"),
    file("NASDAQ", nasdaq("ABC")).replace("Test Issue", "ETF"),
    file("NASDAQ", nasdaq("ABC")).replace("|100|N|", "|100|?|"),
    file("NASDAQ", nasdaq("A/B")), file("NASDAQ", nasdaq("")),
])
def test_malformed_files_are_rejected(bad):
    with pytest.raises(ValueError):
        listings._parse(bad, "NASDAQ")


@pytest.fixture
def feeds(monkeypatch, tmp_path):
    provider = Mock()
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        monkeypatch.setattr(listings.market_client, "get", lambda: client)
        monkeypatch.setattr(listings, "_MINIMUM", {"NASDAQ": 1, "NYSE": 1})
        monkeypatch.setattr(listings, "_ETF_MINIMUM", {"NASDAQ": 1, "NYSE Arca": 1})
        yield DiskCache(tmp_path), provider


def pair(stamp=STAMP, other_stamp=None, extra=()):
    return [
        httpx.Response(200, text=file("NASDAQ", nasdaq("ZZZ"), QQQ, *extra, stamp=stamp)),
        httpx.Response(200, text=file("NYSE", nyse("BRK.B", "Company   B "), SPY, stamp=other_stamp or stamp)),
    ]


def test_stock_and_etf_share_one_download_and_keep_complete_cached_pair(feeds):
    cache, provider = feeds
    provider.side_effect = [*pair(extra=[QQQ.replace("QQQ", "MORE")]), *pair()]
    etfs = listings.get_etf_listings(cache, NOW)
    stocks = listings.get_listings(cache, NOW)
    assert not etfs["stale"] and stocks["as_of"] == etfs["as_of"]
    assert [r["symbol"] for r in etfs["rows"]] == ["MORE", "QQQ", "SPY"]
    assert [r["symbol"] for r in stocks["rows"]] == ["BRK-B", "ZZZ"]
    assert provider.call_count == 2
    fallback = listings.get_etf_listings(cache, NOW, refresh=True)
    assert fallback["rows"] == etfs["rows"] and fallback["stale"] and fallback["warnings"]
    assert listings.get_listings(cache, NOW) == stocks
    assert provider.call_count == 4


def test_full_download_stable_sort_and_hourly_refresh(feeds):
    cache, provider = feeds
    provider.side_effect = [*pair(), *pair("1229202604:30", extra=[nasdaq("NEW")])]
    first = listings.get_listings(cache, NOW)
    assert first == {
        "as_of": "2026-12-29", "warnings": [], "stale": False,
        "rows": [
            {"exchange": "NYSE", "symbol": "BRK-B", "listed_symbol": "BRK.B", "name": "Company B"},
            {"exchange": "NASDAQ", "symbol": "ZZZ", "listed_symbol": "ZZZ", "name": "Company - Common Stock"},
        ],
    }
    assert listings.get_listings(cache, NOW + timedelta(minutes=59)) == first
    assert [call.args[0].url.path.split("/")[-1] for call in provider.call_args_list] == [
        "nasdaqlisted.txt", "otherlisted.txt"
    ]
    next_day = listings.get_listings(cache, NOW + timedelta(hours=1))
    assert provider.call_count == 4 and [r["symbol"] for r in next_day["rows"]] == ["BRK-B", "NEW", "ZZZ"]


@pytest.mark.parametrize("broken", [
    pair(other_stamp="1228202603:01"), pair(stamp="1230202603:01"), pair(stamp="1201202603:01"),
    pair(extra=[nasdaq("BRK-B")]), pair(extra=[nasdaq("ZZZ")]), pair(extra=[nasdaq("SPY")]), pair(extra=[QQQ]),
    [httpx.Response(200, text=file("NASDAQ", nasdaq("ZZZ"))), pair()[1]],
    [httpx.Response(200, text=file("NASDAQ", nasdaq("ZZZ"))), httpx.Response(503)],
    [httpx.ReadTimeout("offline")],
])
def test_cold_failure_cannot_publish_partial_colliding_or_mixed_vintages(feeds, broken):
    cache, provider = feeds
    provider.side_effect = broken
    with pytest.raises(HTTPException) as exc:
        listings.get_listings(cache, NOW)
    assert exc.value.status_code == 502
    assert not cache.get_bytes(listings._NAMESPACE, listings._KEY, max_age_seconds=None)


def test_refresh_falls_back_to_the_last_complete_pair_without_overwriting_it(feeds):
    cache, provider = feeds
    provider.side_effect = [
        *pair(extra=[nasdaq("GOOD")]), *pair(), *pair("1228202603:01", extra=[nasdaq("BAD")]),
        httpx.Response(200, text="truncated"), httpx.Response(403),
    ]
    good = listings.get_listings(cache, NOW)
    for _ in range(3):
        result = listings.get_listings(cache, NOW, refresh=True)
        assert result["stale"] and result["warnings"]
        assert result["rows"] == good["rows"] and result["as_of"] == good["as_of"]
    assert listings.get_listings(cache, NOW) == good
    with pytest.raises(HTTPException):
        listings.get_listings(cache, NOW + timedelta(days=8))


def test_production_safety_floor_and_corrupted_cache(feeds, monkeypatch):
    cache, provider = feeds
    provider.side_effect = [*pair(), *pair()]
    first = listings.get_listings(cache, NOW)
    bad = cache.get_json(listings._NAMESPACE, listings._KEY, max_age_seconds=None)
    bad["rows"].pop()
    cache.put_json(listings._NAMESPACE, listings._KEY, bad)
    assert listings.get_listings(cache, NOW) == first and provider.call_count == 4
    monkeypatch.setattr(listings, "_MINIMUM", {"NASDAQ": 2, "NYSE": 2})
    provider.side_effect = pair()
    with pytest.raises(HTTPException):
        listings.get_listings(cache, NOW)


def test_prior_session_file_and_oversized_download(feeds, monkeypatch):
    cache, provider = feeds
    provider.side_effect = [*pair("1224202603:01"), *pair()]
    result = listings.get_listings(cache, NOW)
    assert result["stale"] and result["warnings"] and result["as_of"] == "2026-12-24"
    monkeypatch.setattr(listings, "_MAX_BYTES", 10)
    with pytest.raises(ValueError):
        listings._download("nasdaqlisted.txt")
