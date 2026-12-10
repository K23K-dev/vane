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
