from datetime import datetime, timedelta

import pytest

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import market_quotes as market


CLOSE = datetime(2026, 12, 28, 16, 0, 1, tzinfo=EASTERN)
NOW = datetime(2026, 12, 29, 7, tzinfo=EASTERN)


def quote(symbol="TEST", **overrides):
    return {
        "symbol": symbol, "market": "us_market", "currency": "USD", "quoteType": "EQUITY",
        "financialCurrency": "USD", "exchange": "NMS", "regularMarketTime": CLOSE.timestamp(),
        "regularMarketPrice": 110, "regularMarketPreviousClose": 100, "regularMarketOpen": 104,
        "regularMarketDayHigh": 115, "regularMarketDayLow": 102, "regularMarketVolume": 6000,
        "firstTradeDateMilliseconds": 1300000000000, "averageDailyVolume10Day": 3000,
        "fiftyDayAverage": 120, "twoHundredDayAverage": 135, "sector": "Technology",
        "industry": "Hardware", "sharesOutstanding": 1000, "floatShares": 500,
        "averageAnalystRating": "2.2 - Buy", "marketCap": 110000, "epsTrailingTwelveMonths": 5,
        "trailingAnnualDividendRate": 2, "bookValue": 10, "preMarketPrice": 115, **overrides,
    }


def test_session_metrics_and_lagged_averages():
    result = market._quote(quote(), CLOSE.date(), NOW)
    assert result["exchange"] == "NASDAQ"
    assert result["price"] == 110 and result["pe"] == 22
    assert result["sector"] == "Technology"
    assert result["previous"] == {"S038": 100, "S026": 3000, "S097.50": 120, "S097.200": 135}
    metrics = result["metrics"]
    assert metrics.keys() <= market.BULK_KEYS
    assert metrics["S041"] == pytest.approx(10)
    assert metrics["S042"] == 10
    assert metrics["S046"] == 6000 and metrics["S040"] == 660000 and metrics["S043"] == 2
    assert metrics["S045"] == pytest.approx(1500 / 102)
    assert metrics["S162"] == 110000 and metrics["S164"] == 11 and metrics["S168"] == 22
    assert metrics["S257"] == 2 and metrics["S256"] == 40 and metrics["S259"] == pytest.approx(200 / 110)
    assert metrics["S001"] == 2.2 and metrics["S007"] == 50 and metrics["S010"] == "Hardware"


def test_unknowns_and_conflicting_units_stay_missing():
    result = market._quote(quote(financialCurrency="EUR", floatShares=5000, regularMarketVolume=True,
                                 regularMarketDayLow=120, marketCap=float("inf")), CLOSE.date(), NOW)
    assert "pe" not in result
    assert not set(result["metrics"]) & {"S007", "S008", "S046", "S045", "S162", "S164", "S168", "S108", "S257"}
    loss = market._quote(quote(epsTrailingTwelveMonths=-5), CLOSE.date(), NOW)
    assert loss["metrics"]["S108"] == -5 and "pe" not in loss
    assert "S164" not in market._quote(quote("BRK-B"), CLOSE.date(), NOW)["metrics"]


def test_identity_date_and_collision_guards():
    assert market._symbols(["BRK.B", "BRK.B", "PREF^A", "X/Y", "ABC-WT"]) == ["BRK-B"]
    assert market._symbols(["BRK.B", "BRK-B"]) == []
    rows = [quote("UNREQUESTED"), quote("TEST"), quote("TEST"), quote("BRK-B", exchange="NYQ")]
    assert set(market._parse(rows, ["TEST", "BRK-B"], CLOSE.date(), NOW)) == {"BRK-B"}
    for changes in ({"currency": "CAD"}, {"market": "uk_market"}, {"quoteType": "ETF"},
                    {"exchange": "ASE"}, {"regularMarketTime": NOW.timestamp()},
                    {"regularMarketTime": (CLOSE - timedelta(days=4)).timestamp()},
                    {"regularMarketPrice": 0}, {"regularMarketPrice": float("nan")}):
        assert market._quote(quote(**changes), CLOSE.date(), NOW) is None


def test_query_size_and_count_are_bounded():
    symbols = ["ABCDE-A"] * 7000
    pages = list(market._batches(symbols))
    assert 7 <= len(pages) <= 12
    assert all(len(page) <= 900 and len("%2C".join(page)) <= 6400 for page in pages)
    assert [item for page in pages for item in page] == symbols


def test_intraday_uses_only_previous_close_and_same_session_cache(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    live = NOW.replace(hour=12)
    called = []

    def get(names, deadline, asset):
        called.append(names)
        if len(called) == 1:
            return [quote()]
        return [quote(regularMarketTime=live.timestamp(), regularMarketPrice=200, marketCap=200000)]

    monkeypatch.setattr(market, "_load", get)
    first = market.get_quotes(cache, NOW, symbols=["TEST"])
    assert first["as_of"] == "2026-12-28"
    assert market.get_quotes(cache, live, symbols=["TEST"]) == first
    assert len(called) == 1
    refreshed = market.get_quotes(cache, live, refresh=True, symbols=["TEST"])
    assert refreshed["quotes"]["TEST"]["price"] == 110
    cold = market.get_quotes(DiskCache(tmp_path / "cold"), live, symbols=["TEST"])
    assert cold["as_of"] == "2026-12-28" and cold["warnings"]
    row = cold["quotes"]["TEST"]
    assert row["previous_close"] and row["price"] == 100 and row["metrics"]["S162"] == 100000
    assert not set(row["metrics"]) & {"S041", "S042", "S043", "S045", "S046", "S036"}


def test_outage_preserves_cached_date_and_unpriced_listings(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(market, "_load", lambda names, deadline, asset: [quote()])
    market.get_quotes(cache, NOW, symbols=["TEST"])

    def down(*args):
        raise TimeoutError

    monkeypatch.setattr(market, "_load", down)
    fallback = market.get_quotes(cache, NOW + timedelta(days=1), symbols=["TEST"])
    assert fallback["stale"] and fallback["warnings"] and fallback["as_of"] == CLOSE.date().isoformat()
    empty = market.get_quotes(cache, NOW, symbols=["OTHER"])
    assert empty["stale"] and not empty["quotes"] and empty["as_of"] is None


def test_preferred_symbols_keep_prices_and_omit_common_fundamentals():
    assert market._symbols(["ABR-PB", "PR-P", "ABC-WI", "TEST-WD"]) == ["ABC-WI", "ABR-PB", "PR-P", "TEST-WD"]
    row = market._quote(quote("ABR-PB", exchange="NYQ"), CLOSE.date(), NOW)
    assert row["price"] == 110 and row["exchange"] == "NYSE"
    assert "pe" not in row and not set(row["metrics"]) & {"S108", "S162", "S168", "S257"}


@pytest.mark.parametrize(("code", "venue"), [
    ("PCX", "NYSE Arca"), ("BTS", "Cboe BZX"), ("TEX", "TXSE"), ("NMS", "NASDAQ"), ("NYQ", "NYSE"),
    ("CXI", "NYSE Texas"), ("TXS", "TXSE"), ("BATS", "Cboe BZX"), ("CBOE", "Cboe BZX"), ("IEX", "IEX"),
])
def test_etf_assets_fee_units_and_undated_nav(code, venue):
    raw = quote(quoteType="ETF", exchange=code, totalAssets=1000000, netExpenseRatio=0.0945, navPrice=108)
    row = market._quote(raw, CLOSE.date(), NOW, "etf")
    assert row["price"] == 110 and row["exchange"] == venue
    assert "pe" not in row and "sector" not in row
    fields = row["metrics"]
    assert fields.keys() <= market.ETF_BULK_KEYS and fields["E007"] == venue and fields["E015"] == "USD"
    assert fields["E109"] == 0.0945 and fields["E107"] == 1000000 and fields["E113"] == 108
    assert "E022" not in fields and "S168" not in fields and "S018" not in fields
    assert market._quote(raw, CLOSE.date(), NOW) is None


def test_cache_isolated_by_asset_and_malformed_fund_values(monkeypatch, tmp_path):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(market, "_load", lambda *args: [quote()])
    assert market.get_quotes(cache, NOW, symbols=["TEST"])["quotes"]
    assert not market.get_quotes(cache, NOW, symbols=["TEST"], asset="etf")["quotes"]
    raw = quote(quoteType="ETF", totalAssets=-1, netExpenseRatio=0, navPrice=float("nan"))
    fields = market._quote(raw, CLOSE.date(), NOW, "etf")["metrics"]
    assert fields["E109"] == 0 and "E107" not in fields and "E113" not in fields


def test_logo_allowlist_applies_to_quote_and_cached_rows():
    safe = "https://s.yimg.com/lb/brands/150x150_apple.png"
    row = market._quote(quote(companyLogoUrl="https://other.invalid/x.png", logoUrl=safe), CLOSE.date(), NOW)
    assert row["logo"] == safe
    snapshot = {"quotes": {"TEST": row}, "as_of": "2026-12-28", "warnings": []}
    assert market._cached(snapshot, CLOSE.date(), ["TEST"])
    for unsafe in ("http://s.yimg.com/lb/brands/logo.png", "https://s.yimg.com.evil.example/lb/brands/logo.png",
                   safe + "?q=1", safe.replace("apple", "a/b"), safe.replace("apple", "é"),
                   safe.replace("apple", "..%2Flogo"), safe.replace(".png", ".svg")):
        assert "logo" not in market._quote(quote(companyLogoUrl=unsafe), CLOSE.date(), NOW)
        row["logo"] = unsafe
        assert not market._cached(snapshot, CLOSE.date(), ["TEST"])
