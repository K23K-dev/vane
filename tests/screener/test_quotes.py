from datetime import datetime, timedelta

import httpx
import pytest

from quantdesk.screener import quotes as feeds
from quantdesk.cache import DiskCache


SP = b"""<table id="constituents">
<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>GICS Sub-Industry</th><th>CIK</th></tr>
<tr><td>BRK.B</td><td>Berkshire</td><td>Financials</td><td>Holdings</td><td>0001067983</td></tr>
<tr><td>AAA</td><td>Company A</td><td>Industrials</td><td>Machinery</td><td>0000000001</td></tr>
</table>"""
NDX = b"""<table id="constituents">
<tr><th>Ticker</th><th>Company</th><th>ISIN</th><th>ICB Industry [2]</th><th>ICB Subsector [2]</th></tr>
<tr><td>AAA</td><td>Company A</td><td>US1</td><td>Technology</td><td>Hardware</td></tr>
<tr><td>BBB</td><td>Company B</td><td>US2</td><td>Technology</td><td>Software</td></tr>
</table>"""


def test_merges_indexes_without_overwriting_sp_metadata(monkeypatch, tmp_path):
    def source(cache, index, url, size):
        return feeds._members(SP if index == "sp500" else NDX, index)

    monkeypatch.setattr(feeds, "_index", source)
    rows = {row["symbol"]: row for row in feeds.constituents(tmp_path)}
    assert rows.keys() == {"AAA", "BBB", "BRK-B"}
    assert rows["AAA"] == {
        "symbol": "AAA", "name": "Company A", "sector": "Industrials", "industry": "Machinery",
        "cik": 1, "sp500": True, "nasdaq100": True,
    }
    assert rows["BRK-B"]["cik"] == 1067983 and not rows["BRK-B"]["nasdaq100"]
    assert rows["BBB"]["sector"] == "Information Technology" and rows["BBB"]["cik"] is None
    assert not rows["BBB"]["sp500"] and rows["BBB"]["nasdaq100"]


def test_incomplete_index_does_not_replace_saved_universe(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    url = feeds.SP500
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=SP))) as client:
        monkeypatch.setattr(feeds.market_client, "get", lambda: client)
        with pytest.raises(ValueError, match="Incomplete"):
            feeds._index(cache, "sp500", url, 500)
        good = feeds._index(cache, "sp500", url, 2)
        original = cache.get_json

        def expire(namespace, key, *, max_age_seconds):
            return None if max_age_seconds == 86400 else original(namespace, key, max_age_seconds=max_age_seconds)

        monkeypatch.setattr(cache, "get_json", expire)
        assert feeds._index(cache, "sp500", url, 500) == good


def test_quotes_distinguish_regular_prices_single_earnings_dates_and_cboe_listings(monkeypatch):
    now = datetime.now(feeds.EASTERN)
    tomorrow = now + timedelta(days=1)
    raw = {
        "currency": "USD", "market": "us_market", "quoteType": "EQUITY",
        "regularMarketPrice": 80, "postMarketPrice": 87, "regularMarketTime": now.timestamp(),
        "marketCap": 15e9, "fiftyTwoWeekHigh": 100, "twoHundredDayAverage": 90,
        "trailingPE": 20, "epsTrailingTwelveMonths": 4,
        "earningsTimestampStart": tomorrow.timestamp(), "earningsTimestampEnd": tomorrow.timestamp(),
    }
    rows = {
        "BRK-B": dict(raw, exchange="NYQ"),
        "ABC": dict(raw, exchange="unknown", fullExchangeName="NasdaqGS"),
        "XYZ": dict(raw, trailingPE=-5, epsTrailingTwelveMonths=-16, fiftyTwoWeekHigh=75,
                    earningsTimestampEnd=(tomorrow + timedelta(days=1)).timestamp()),
        "FX": dict(raw, currency="EUR"), "BAD": dict(raw, regularMarketPrice=float("nan")),
        "OLD": dict(raw, regularMarketTime=None),
    }
    monkeypatch.setattr(feeds, "_fetch_quotes", lambda symbols: (rows, False))
    directory = 'Company Name, Stock Symbol, DPM Name\n"Berkshire, Inc.","BRK.B","Venue"'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=directory))) as client:
        monkeypatch.setattr(feeds.market_client, "get", lambda: client)
        result = feeds.quotes(list(rows))
    assert result.keys() == {"BRK-B", "ABC", "XYZ"}
    assert result["BRK-B"] == {
        "price": 80, "market_cap": 15e9, "as_of": now.date().isoformat(), "high_52w": 100, "exchange": "NYSE",
        "avg_200d": 90, "pe": 20, "eps": 4, "earnings": tomorrow.date().isoformat(), "options": True,
    }
    assert result["ABC"]["exchange"] == "NASDAQ"
    assert result["XYZ"]["exchange"] is None
    assert result["XYZ"]["eps"] == -16
    assert all(result["XYZ"][k] is None for k in ("earnings", "options", "pe", "high_52w"))


def test_cboe_outage_is_unknown_and_no_symbol_list_makes_no_requests(monkeypatch):
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        monkeypatch.setattr(feeds.market_client, "get", lambda: client)
        assert feeds._option_symbols() == set()
    monkeypatch.setattr(feeds, "_fetch_quotes", lambda symbols: pytest.fail("unexpected quote request"))
    assert feeds.quotes([]) == {}
