from datetime import UTC, date, datetime, timedelta
from hashlib import sha256

import httpx
import pytest

from quantdesk import option_opcalc as provider
from quantdesk.cache import DiskCache

NOW = datetime(2026, 12, 10, 18, tzinfo=UTC)
EXPIRY = date(2027, 1, 8)
TOKEN = "test-only"
KEY = sha256(TOKEN.encode()).hexdigest()
PARAMS = {"symbol": "QQQ", "expiry": EXPIRY.isoformat()}
LISTING = {"symbol": "QQQ", "expirations": [
    {"expiry": "2026-12-09"}, {"expiry": "2026-12-10"}, {"expiry": "2027-01-08"},
    {"expiry": "2027-01-15"},
]}


def row(strike, **changes):
    # Official /api/data/chain schema: IV is whole percent, last has no trade time.
    return {"strike": strike, "bid": 9.8, "ask": 10, "last": 9.9, "mid": 9.9,
            "volume": 2210, "openInterest": 12930, "iv": 29.9, **changes}


def chain(*puts):
    return {"symbol": "QQQ", "expiry": EXPIRY.isoformat(), "underlyingPrice": 650, "daysToExpiry": 29,
            "interestRate": 4.16, "calls": [row(650)], "puts": list(puts)}


@pytest.fixture(autouse=True)
def reset_rate_limit(monkeypatch):
    provider._recent_requests.clear()
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    yield
    provider._recent_requests.clear()


def test_requests_only_one_expiry_and_preserves_bid_offer_and_market_iv(tmp_path, monkeypatch):
    requests = []
    def get(url, *, params, headers, timeout, follow_redirects):
        assert headers["Authorization"] == "Bearer " + TOKEN
        assert TOKEN not in url and timeout <= 5 and not follow_redirects
        requests.append((url.rsplit("/", 1)[1], params.copy()))
        data = LISTING if url.endswith("/expirations") else chain(row(645), row(650))
        return httpx.Response(200, json={"success": True, "data": data})
    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    result = provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    assert result.ticker == "QQQ"
    assert result.source == "Options Profit Calculator" and result.quote_kind == "delayed"
    assert result.expiry == EXPIRY and result.spot == 650 and result.dte == 29
    assert result.quote_as_of is result.quote_date is result.spot_as_of is None
    assert result.puts[0].symbol == "QQQ270108P00645000"
    assert result.puts[0].bid == 9.8 and result.puts[0].ask == 10
    assert result.puts[0].iv == pytest.approx(0.299) and result.puts[0].last_trade_at is None
    assert result.puts[0].volume == 2210 and result.puts[0].open_interest == 12930
    again = provider.load_opcalc_puts(EXPIRY, NOW + timedelta(minutes=5), TOKEN, cache)
    assert again.fetched_at == NOW
    assert requests == [("expirations", {"symbol": "QQQ"}), ("chain", PARAMS)]
    later = provider.load_opcalc_puts(EXPIRY, NOW + timedelta(minutes=31), TOKEN, cache)
    assert later.fetched_at > NOW and requests[-1] == ("chain", PARAMS) and len(requests) == 3


def test_symbols_have_separate_quote_caches_and_share_one_budget(tmp_path, monkeypatch):
    requests = []

    def get(url, *, params, **kwargs):
        ticker = params["symbol"]
        requests.append((url.rsplit("/", 1)[1], ticker))
        data = LISTING if url.endswith("/expirations") else chain(row(645))
        return httpx.Response(200, json={"success": True, "data": {**data, "symbol": ticker}})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    for ticker, root in [("QQQ", "QQQ"), ("AAPL", "AAPL"), ("BRK-B", "BRKB")] * 2:
        result = provider.load_opcalc_puts(EXPIRY, NOW, TOKEN, cache, ticker)
        assert result.ticker == ticker
        assert result.puts[0].symbol == f"{root}270108P00645000"
    unavailable = provider.load_opcalc_puts(date(2027, 1, 9), NOW, TOKEN, cache, ticker="AAPL")
    assert unavailable.ticker == "AAPL" and "AAPL" in unavailable.warnings[0]
    assert requests == [(endpoint, ticker) for ticker in ("QQQ", "AAPL", "BRK-B")
                        for endpoint in ("expirations", "chain")]
    day = datetime.now(provider.EASTERN).date()
    usage = cache.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None)
    assert usage["daily"] == usage["monthly"] == 6


@pytest.mark.parametrize("call_first", [True, False])
def test_calls_and_puts_use_one_expiry_request_and_quota(tmp_path, monkeypatch, call_first):
    requests = []

    def get(url, *, params, **kwargs):
        requests.append((url.rsplit("/", 1)[1], params))
        data = LISTING if url.endswith("/expirations") else {
            **chain(row(645)), "calls": [row(700, bid=1.23, ask=1.27, iv=19.5)],
        }
        return httpx.Response(200, json={"success": True, "data": {**data, "symbol": "BRK-B"}})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    loaders = [provider.load_opcalc_calls, provider.load_opcalc_puts]
    if not call_first:
        loaders.reverse()
    first = loaders[0](None, NOW, TOKEN, cache, "BRK-B")
    second = loaders[1](EXPIRY, NOW + timedelta(minutes=5), TOKEN, cache, "BRK-B")
    calls, puts = (first, second) if call_first else (second, first)
    assert first.fetched_at == second.fetched_at == NOW
    assert calls.has_quotes() and calls.expiry == puts.expiry == EXPIRY
    assert calls.quote_kind == "delayed" and calls.spot == puts.spot == 650
    assert "puts" not in calls.model_dump() and "calls" not in puts.model_dump()
    assert puts.puts[0].symbol == "BRKB270108P00645000"
    call, = calls.calls
    assert call.symbol == "BRKB270108C00700000"
    assert (call.bid, call.ask, call.iv) == pytest.approx((1.23, 1.27, .195))
    assert requests == [("expirations", {"symbol": "BRK-B"}), ("chain", {**PARAMS, "symbol": "BRK-B"})]
    day = datetime.now(provider.EASTERN).date()
    usage = cache.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None)
    assert usage["daily"] == usage["monthly"] == 2


def test_calls_filter_adjusted_crossed_ambiguous_and_mismatched_rows():
    data = chain(row(650))
    data["calls"] = [
        row(600), row(630, contractSize="MINI"), row(640, multiplier=10), row(645, bid=11),
        row(650, contractSymbol="QQQ270108P00650000"), row(655, contractSymbol="SPY270108C00655000"),
        row(660, contractSymbol="QQQ270115C00660000"), row(665, contractSymbol="QQQ270108C00666000"),
        row(670, currency="CAD"), row(675, optionType="PUT"), row(680), row(680), row(690, type="p"),
        row(700, contractSymbol="QQQ270108C00700000", type="C"), row(805),
    ]
    result = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY], snapshot_type=provider.CallSnapshot)
    assert [r.symbol for r in result.calls] == ["QQQ270108C00700000"]


@pytest.mark.parametrize("calls", [None, [], [row(650, bid=0)], [row(650, contractSymbol="QQQ270108P00650000")]])
def test_missing_calls_never_return_puts_or_repeat_the_request(tmp_path, monkeypatch, calls):
    requests = []
    payload = chain(row(650))
    if calls is None:
        payload.pop("calls")
    else:
        payload["calls"] = calls

    def get(url, **kwargs):
        requests.append(url.rsplit("/", 1)[1])
        data = LISTING if url.endswith("/expirations") else payload
        return httpx.Response(200, json={"success": True, "data": data})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    for _ in range(2):
        with pytest.raises(provider.OpCalcError, match="QQQ call"):
            provider.load_opcalc_calls(EXPIRY, NOW, TOKEN, cache)
    assert provider.load_opcalc_puts(EXPIRY, NOW, TOKEN, cache).puts[0].symbol == "QQQ270108P00650000"
    assert requests == ["expirations", "chain"]


def test_rejects_response_and_contracts_for_other_tickers(tmp_path, monkeypatch):
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: httpx.Response(200, json={"success": True, "data": LISTING}))
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider.load_opcalc_puts(None, NOW, TOKEN, DiskCache(tmp_path), "AAPL")
    assert provider._parse_dates(LISTING, NOW, "AAPL") == []
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider._parse_chain(chain(row(645)), EXPIRY, NOW, [EXPIRY], "AAPL")
    data = chain(row(645, contractSymbol="QQQ270108P00645000"))
    data["symbol"] = "AAPL"
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider._parse_chain(data, EXPIRY, NOW, [EXPIRY], "AAPL")


def test_stock_expirations_end_before_late_trading_funds():
    now = NOW.replace(hour=21, minute=5)
    assert NOW.date() not in provider._parse_dates({**LISTING, "symbol": "AAPL"}, now, "AAPL")
    assert NOW.date() in provider._parse_dates({**LISTING, "symbol": "SPY"}, now, "SPY")


def test_expired_duplicate_adjusted_and_crossed_contracts():
    data = chain(row(500), row(620), row(620), row(630, bid=11), row(640, multiplier=10),
                 row(645, contractSymbol="QQQ1270108P00645000"), row(646, iv=None),
                 row(650, volume=0), row(655, bid=0, iv=None))
    result = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY])
    assert [(r.strike, r.iv) for r in result.puts] == [(646, None), (650, pytest.approx(0.299)), (655, None)]
    assert result.puts[1].volume == 0 and result.puts[-1].bid == 0
    assert date(2026, 12, 10) in provider._parse_dates(LISTING, NOW)
    assert date(2026, 12, 10) not in provider._parse_dates(LISTING, NOW.replace(hour=23))


@pytest.mark.parametrize("payload", [
    {"symbol": "SPY", "expiry": EXPIRY.isoformat(), "puts": [row(645)]},
    {"symbol": "QQQ", "expiry": "2027-01-15", "puts": [row(645)]},
    chain(), chain(row(645, bid=12, ask=10)),
])
def test_rejects_incomplete_or_unrelated_chain(payload):
    with pytest.raises(provider.OpCalcError):
        provider._parse_chain(payload, EXPIRY, NOW, [EXPIRY])


def test_invalid_expiry_does_not_make_chain_request(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    cache.put_json(provider.NAMESPACE, f"{KEY}:expirations:{NOW.date()}", LISTING)
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: pytest.fail("unexpected HTTP call"))
    result = provider.load_opcalc_puts(date(2027, 1, 9), NOW, TOKEN, cache)
    assert result.expiry is None and EXPIRY in result.expirations and result.warnings
    result = provider.load_opcalc_calls(date(2027, 1, 9), NOW, TOKEN, cache)
    assert result.expiry is None and EXPIRY in result.expirations and not result.calls and result.warnings


@pytest.mark.parametrize("status,fragment", [(401, "key"), (429, "limit"), (503, "could not")])
def test_suppresses_raw_error_and_credentials(tmp_path, monkeypatch, status, fragment):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: httpx.Response(status, text=TOKEN))
    with pytest.raises(provider.OpCalcError, match=fragment) as error:
        provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    assert TOKEN not in str(error.value)


def test_free_quota_guard_prevents_network_call(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    day = datetime.now(provider.EASTERN).date()
    cache.put_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}",
                   {"daily": 33, "monthly": 33, "date": day.isoformat()})
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: pytest.fail("unexpected HTTP call"))
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_puts(None, NOW, TOKEN, cache, "AAPL")
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_calls(None, NOW, TOKEN, cache, "AAPL")
