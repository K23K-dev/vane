"""Offline integration checks for the local screener's optional detail layer."""

from copy import deepcopy
from csv import DictReader
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import api, details, funds, issuers

DAY = "2026-12-28"
NOW = datetime(2026, 12, 29, 8, tzinfo=EASTERN)


def row(symbol="ABC"):
    return {
        "symbol": symbol, "name": f"{symbol} Company", "sector": "Technology",
        "price": 100.0, "metrics": {"S038": 100.004}, "previous": {"S038": 98.125},
    }


def summary(symbol="ABC", kind="EQUITY"):
    return {
        "price": {"symbol": symbol, "quoteType": kind, "currency": "USD", "exchange": "NMS"},
        "assetProfile": {"sector": "Industrials", "industry": "Automation"},
        "defaultKeyStatistics": {"floatShares": 750, "sharesOutstanding": 1000},
        "financialData": {"financialCurrency": "USD", "recommendationMean": 2.5, "targetMeanPrice": 125},
        "calendarEvents": {"earnings": {"earningsDate": [int(datetime(2027, 1, 29, 20, tzinfo=UTC).timestamp())]}},
    }


@pytest.fixture
def cache(tmp_path):
    return DiskCache(tmp_path)


@pytest.fixture
def feeds(monkeypatch):
    def fetch(path, section, deadline, **params):
        symbol = path.split("/")[-1]
        if section == "quoteSummary":
            return summary(symbol, "ETF" if "fundProfile" in params["modules"] else "EQUITY")
        if section == "chart":
            assert params == {"range": "1mo", "interval": "5m", "includePrePost": "false"}
            return {"symbol": symbol}
        raise AssertionError(section)

    def report(symbol, price, info, as_of):
        return {
            "S126": 12345.0, "S9001": None, "S9002": float("inf"), "S9003": float("nan"),
            "period": "2026-09-30", "annual": "2025-12-31", "forecast": "2026-12-31", "balance": "2026-06-30",
        }

    sources = SimpleNamespace(
        fetch=Mock(side_effect=fetch), report=Mock(side_effect=report),
        fund=Mock(return_value={"E107": 1_000_000, "E001": "Equity"}),
        intraday=Mock(return_value={"S102": 100.55}),
        quotes=Mock(return_value={"ABC": {"currency": "USD", "quoteType": "EQUITY"}}),
        members=Mock(return_value=["ABC"]),
    )
    monkeypatch.setattr(api, "_fetch", sources.fetch)
    monkeypatch.setattr(issuers, "issuer_metrics", sources.report)
    monkeypatch.setattr(funds, "fund_metrics", sources.fund)
    monkeypatch.setattr(details, "session_metrics", sources.intraday)
    monkeypatch.setattr(details, "supplement_metrics", lambda *_: {})
    monkeypatch.setattr(details, "_quotes", sources.quotes)
    monkeypatch.setattr(details, "members", sources.members)
    return sources


@pytest.fixture
def snapshot():
    return {"asset": "stock", "as_of": DAY, "rows": [row()]}


def test_profile_cache_separates_asset_symbol_and_day(cache, feeds):
    a = details.profile(cache, "ABC", "stock", DAY, 123.0)
    assert details.profile(cache, "ABC", "stock", DAY, 456.0) == a
    feeds.fetch.assert_called_once_with("v10/finance/quoteSummary/ABC", "quoteSummary", 123.0,
                                        modules=details.MODULES["stock"], formatted="false")
    assert details.profile(cache, "ABC", "etf", DAY, 123.0)["price"]["quoteType"] == "ETF"
    assert "fundProfile" in feeds.fetch.call_args.kwargs["modules"]
    details.profile(cache, "XYZ", "stock", DAY, 123.0)
    details.profile(cache, "ABC", "stock", "2026-12-29", 123.0)
    details.profile(cache, "ABC", "stock", DAY, 123.0, refresh=True)
    assert feeds.fetch.call_count == 5


@pytest.mark.parametrize("field,bad", [("currency", "EUR"), ("symbol", "WRONG"), ("quoteType", "ETF")])
def test_mismatched_profile_cannot_replace_valid_cached_data(cache, feeds, field, bad):
    original = details.profile(cache, "ABC", "stock", DAY, 1.0)
    altered = deepcopy(original)
    altered["price"][field] = bad
    feeds.fetch.side_effect = [altered]
    with pytest.raises(ValueError):
        details.profile(cache, "ABC", "stock", DAY, 1.0, refresh=True)
    assert details.profile(cache, "ABC", "stock", DAY, 1.0) == original
    assert feeds.fetch.call_count == 2


def test_membership_caches_only_successful_complete_lists(cache, monkeypatch):
    members = {f"ABC{chr(65 + n // 26)}{chr(65 + n % 26)}" for n in range(100)}
    upstream = Mock(side_effect=[None, members])
    monkeypatch.setattr(details.httpx, "Client", MagicMock())
    monkeypatch.setattr(details, "_constituents", upstream)
    assert details.members(cache, "nasdaq100") == []
    assert details.members(cache, "nasdaq100") == sorted(members)
    assert details.members(cache, "nasdaq100") == sorted(members)
    assert upstream.call_count == 2


def test_identity_preserves_sector_currency_and_earnings_dates():
    quote = {
        "currency": "USD", "quoteType": "EQUITY",
        # The provider timestamps below cross midnight in UTC.
        "earningsTimestamp": int(datetime(2026, 11, 4, 1, tzinfo=UTC).timestamp()),
        "earningsTimestampStart": int(datetime(2027, 1, 27, 2, tzinfo=UTC).timestamp()),
    }
    indexes = {"S&P 500": ["ABC"], "Nasdaq-100": ["ABC", "ZZZ"]}
    data = details.identity(row(), summary(), quote, DAY, indexes)
    assert data["S005"] == "NASDAQ" and data["S006"] == "Global Select"
    assert data["S007"] == 75 and data["S008"] == 750 and data["S024"] == 1000
    assert data["S009"] == "S&P 500 / Nasdaq-100"
    assert data["S010"] == "Automation" and data["S018"] == "Technology"
    assert data["S017"] == "2026-11-03" and data["S025"] == "2027-01-26"
    assert data["S001"] == 2.5 and data["S022"] == 125 and data["S023"] == pytest.approx(25)
    other = details.identity({**row(), "sector": "Other"}, summary(), {}, DAY, indexes)
    assert other["S018"] == "Industrials" and other["S025"] == "2027-01-29"


def test_identity_rejects_impossible_float_unsupported_target_and_partial_index():
    data = summary()
    data["defaultKeyStatistics"]["floatShares"] = 1100
    data["financialData"].update(financialCurrency="GBP", recommendationMean=float("nan"))
    quote = {"currency": "USD", "quoteType": "ETF", "earningsTimestamp": NOW.timestamp() - 9999000}
    values = details.identity(row(), data, quote, DAY, {"S&P 500": [], "Nasdaq-100": ["ZZZ"]})
    assert set(values).isdisjoint({"S007", "S022", "S023", "S001", "S017"})
    assert values.get("S009") is None
    complete = details.identity(row(), data, {}, DAY, {"S&P 500": ["XYZ"], "Nasdaq-100": ["ZZZ"]})
    assert complete["S009"] == "Neither"


def test_absent_profile_modules_do_not_hide_listing_or_assume_earnings():
    data = summary()
    data.update(assetProfile=None, calendarEvents=None, financialData=None, defaultKeyStatistics=None)
    quote = {"currency": "USD", "quoteType": "EQUITY",
             "earningsTimestamp": datetime(2026, 12, 28, 8, tzinfo=EASTERN).timestamp()}
    values = details.identity(row(), data, quote, DAY, {"S&P 500": ["ABC"], "Nasdaq-100": []})
    assert values["S005"] == "NASDAQ" and values["S018"] == "Technology"
    assert all(values.get(k) is None for k in ("S009", "S010", "S017", "S022", "S023", "S025"))


def test_stock_page_preserves_daily_snapshot_and_remaps_reporting_dates(cache, feeds, snapshot):
    original = deepcopy(snapshot)
    result = details.details_page(cache, snapshot, 0, False, NOW)
    assert snapshot == original
    assert result["asset"] == "stock" and result["as_of"] == DAY and result["next"] is None
    found = result["items"]["ABC"]
    assert found["missing"] == []
    assert found["retrieved"] == NOW.isoformat(timespec="seconds")
    metrics = found["metrics"]
    assert [metrics[f"S{i}"] for i in range(900, 904)] == ["2026-09-30", "2025-12-31", "2026-12-31", "2026-06-30"]
    assert set(metrics).isdisjoint({"period", "annual", "forecast", "balance", "S9001", "S9002", "S9003"})
    assert metrics["S126"] == 12345 and metrics["S102"] == 100.55 and metrics["S009"] == "S&P 500 / Nasdaq-100"
    feeds.intraday.assert_called_once_with({"symbol": "ABC"}, "ABC", "stock", date.fromisoformat(DAY), NOW)
    feeds.fund.assert_not_called()
    assert details.details_page(cache, snapshot, 0, False, NOW + timedelta(minutes=5)) == result
    feeds.report.assert_called_once()
    feeds.quotes.assert_called_once()
    assert feeds.members.call_count == 2


@pytest.mark.parametrize("asset", ["stock", "etf"])
def test_cached_details_drop_retired_metrics_without_refetching_regular_data(asset, cache, feeds, snapshot):
    snapshot["asset"] = asset
    retired = {f"S{i:03}": 123 for i in range(49, 66)}
    if asset == "etf":
        retired.update({f"E{i:03}": 123 for i in range(42, 59)})
    original = {"metrics": {**retired, "S102": 105.50},
                "missing": [], "retrieved": NOW.isoformat()}
    key = details.detail_key(asset, DAY, "ABC", 100.0, "Technology")
    cache.put_json(details.DETAILS, key, original)
    found = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert found == {**original, "metrics": {"S102": 105.50}}
    feeds.fetch.assert_not_called()


@pytest.mark.parametrize("symbol", ["ABC-PA", "ABC-WI", "ABC-WD"])
def test_noncommon_listing_keeps_session_values_without_common_fundamentals(cache, feeds, snapshot, symbol):
    from backend.screener import market_cache
    import json

    snapshot["rows"] = [row(symbol)]
    item = details.details_page(cache, snapshot, 0, False, NOW)["items"][symbol]
    feeds.report.assert_not_called()
    assert not item["missing"] and item["metrics"]["S102"] == 100.55
    assert not {"S024", "S023", "S162", "S022"} & item["metrics"].keys()
    assert api._fundamentals(summary(symbol), symbol, 25) == (None, None)
    old = {"metrics": {"S162": 1e9, "S024": 10000, "S102": 100.55}, "eps_growth": 5, "missing": ["statements"]}
    clean = json.loads(market_cache.regular_detail_payload(json.dumps(old), "stock", symbol))
    assert clean == {"metrics": {"S102": 100.55}, "missing": []}


def test_etf_distribution_timeout_is_retried_without_losing_profile(cache, monkeypatch):
    from backend.screener import market

    data = summary("FND", "ETF")
    data["summaryDetail"] = {"totalAssets": 1000000}
    monkeypatch.setattr(details, "profile", Mock(return_value=data))
    monkeypatch.setattr(api, "_fetch", Mock(return_value={}))
    monkeypatch.setattr(details, "session_metrics", Mock(return_value={}))
    distributions = Mock(side_effect=[TimeoutError(), ({"E909": 3.0}, 4)])
    monkeypatch.setattr(funds, "_distributions", distributions)

    def read():
        return market.market_page(cache, NOW, date.fromisoformat(DAY), "FND", "details", "etf",
                                  directory={"FND": ["NASDAQ", 100, "Other", None]})["items"]["FND"]

    first = read()
    assert first["missing"] == ["distributions"] and first["metrics"]["E107"] == 1000000
    assert read()["metrics"]["E909"] == 3.0
    assert read()["missing"] == [] and distributions.call_count == 2


def test_price_and_sector_changes_invalidate_only_the_detail_row(cache, feeds, snapshot):
    details.details_page(cache, snapshot, 0, False, NOW)
    snapshot["rows"][0]["price"] = 125
    changed = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert changed["metrics"]["S023"] == 0
    snapshot["rows"][0]["sector"] = "Other"
    updated = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert updated["metrics"]["S018"] == "Industrials"
    assert feeds.report.call_count == 3
    assert sum(call.args[1] == "quoteSummary" for call in feeds.fetch.call_args_list) == 1


def test_etf_page_never_fetches_stock_inputs_and_uses_its_own_cache(cache, feeds, snapshot):
    details.details_page(cache, snapshot, 0, False, NOW)
    result = details.details_page(cache, {**snapshot, "asset": "etf"}, 0, False, NOW)
    assert result["items"]["ABC"]["metrics"] == {"E107": 1_000_000, "E001": "Equity", "S102": 100.55}
    feeds.fund.assert_called_once()
    feeds.report.assert_called_once()
    feeds.quotes.assert_called_once()
    assert feeds.members.call_count == 2
    assert feeds.intraday.call_args.args[2] == "etf"


def test_pagination_never_enriches_symbols_outside_the_page(cache, feeds, snapshot):
    names = [f"ROW{n}" for n in range(details.PAGE + 2)]
    snapshot["rows"] = [row(symbol) for symbol in names]
    first = details.details_page(cache, snapshot, 0, False, NOW)
    assert first["next"] == details.PAGE and list(first["items"]) == names[:details.PAGE]
    feeds.quotes.assert_called_once_with(names[:details.PAGE])
    second = details.details_page(cache, snapshot, first["next"], False, NOW)
    assert second["next"] is None and list(second["items"]) == names[-2:]
    assert feeds.report.call_count == len(names)
    assert details.details_page(cache, snapshot, len(names), False, NOW)["items"] == {}
    assert feeds.quotes.call_count == 2


def test_intraday_outage_preserves_statements_and_retries_only_the_missing_row(cache, feeds, snapshot):
    snapshot["rows"].append(row("XYZ"))

    def fails_for_one(result, symbol, *args):
        if symbol == "XYZ":
            raise TimeoutError
        return {"S102": 123}

    feeds.intraday.side_effect = fails_for_one
    first = details.details_page(cache, snapshot, 0, False, NOW)["items"]
    assert first["ABC"]["missing"] == []
    assert first["XYZ"]["missing"] == ["intraday"] and first["XYZ"]["metrics"]["S126"] == 12345
    feeds.intraday.side_effect = None
    retry = details.details_page(cache, snapshot, 0, False, NOW)["items"]
    assert retry["ABC"] == first["ABC"] and retry["XYZ"]["missing"] == []
    assert retry["XYZ"]["metrics"]["S102"] == 100.55
    assert feeds.report.call_count == 3 and feeds.quotes.call_args.args[0] == ["XYZ"]


def test_incomplete_statements_and_failed_profile_do_not_block_intraday(cache, feeds, snapshot):
    feeds.report.side_effect = [dict(S108=4.0), TimeoutError()]
    incomplete = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert incomplete["missing"] == ["statements"]
    assert incomplete["metrics"]["S108"] == 4 and incomplete["metrics"]["S102"] == 100.55
    snapshot["rows"] = [row("XYZ")]
    failed = details.details_page(cache, snapshot, 0, False, NOW)["items"]["XYZ"]
    assert "profile" in failed["missing"] and failed["metrics"]["S102"] == 100.55


def test_failed_refresh_keeps_complete_snapshot_and_flags_cached_fallback(cache, feeds, snapshot):
    first = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    feeds.intraday.side_effect = TimeoutError
    refreshed = details.details_page(cache, snapshot, 0, True, NOW + timedelta(minutes=1))["items"]["ABC"]
    assert refreshed["cached"] and refreshed["metrics"] == first["metrics"]
    assert refreshed["retrieved"] == first["retrieved"]
    assert details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"] == first


def test_incomplete_cache_entry_does_not_block_recovered_intraday_values(cache, feeds, snapshot):
    feeds.intraday.side_effect = TimeoutError
    first = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert first["missing"] == ["intraday"]
    feeds.intraday.side_effect = None
    feeds.report.side_effect = TimeoutError
    updated = details.details_page(cache, snapshot, 0, False, NOW)["items"]["ABC"]
    assert updated["metrics"]["S102"] == 100.55
    assert "intraday" not in updated["missing"]


def test_definition_builder_maps_session_ids_and_date_fields_without_upstream_calls():
    from scripts.build_screener_catalog import build

    browser, tracking = build()
    ledger = list(DictReader(StringIO(tracking)))
    assert len(ledger) == 491
    assert len({r["audit_id"] for r in ledger}) == 491
    for key in ("S032", "S044", "S075", "S102"):
        matching = [r for r in ledger if r["key"] == key]
        assert {r["asset"] for r in matching} == {"Stock", "ETF"}
        assert all(r["implementation"] == "Mapped" for r in matching)
        assert f'"{key}": ["both"' in browser
    for key in (f"S{i:03}" for i in range(49, 66)):
        matching = [r for r in ledger if r["key"] == key]
        assert {r["asset"] for r in matching} == {"Stock", "ETF"}
        assert all(r["implementation"] == "Retired" for r in matching)
        assert f'"{key}":' not in browser
    for key in ("S900", "S901", "S902", "S903"):
        assert f'"{key}": ["stock"' in browser
        assert all(r["audit_id"] != key for r in ledger)


def test_details_route_requires_a_matching_daily_snapshot(cache, feeds, snapshot):
    app = FastAPI()
    app.include_router(api.screener_router(cache))
    with TestClient(app) as client:
        url = "/api/screener/details?symbols=abc&as_of=" + DAY
        assert client.get(url).status_code == 409
        cache.put_json(api._NAMESPACE, "stock:ABC", snapshot)
        assert client.get(url.replace(DAY, "2026-12-24")).status_code == 409
        assert client.get(url + "&offset=-1").status_code == 422
        assert client.get(url + "&asset=bond").status_code == 422
        assert client.get(url).json()["items"]["ABC"]["metrics"]["S126"] == 12345
        feeds.report.assert_called_once()
