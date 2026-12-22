from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest

from backend.backtest.api import treasury_rates
from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market import fred_daily as daily
from backend.market.indicators import INDICATORS, MarketService
from backend.settings import PAGES_URL

NOW = datetime(2026, 12, 16, 21, tzinfo=UTC)
MIRROR = f"{PAGES_URL}/fred-daily.zip"


def archive(*, middle="4.2", last="2026-12-16"):
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("README.txt", "FRED Graph Observations")
        z.writestr("daily.csv", (
            "observation_date,DGS10,T10Y2Y,EFFR,DGS3MO\n"
            "2026-12-14,4.0,0.1,4.5,4.1\n"
            f"2026-12-15,4.1,0.1,4.5,{middle}\n"
            f"{last},4.2,-0.1,4.5,4.3\n"
        ))
        z.writestr("daily,_close.csv", (
            "observation_date,VIXCLS,VXNCLS\n"
            "2026-12-14,23,30\n"
            "2026-12-15,24,31\n"
            f"{last},25,32\n"
        ))
    return data.getvalue()


@pytest.fixture(autouse=True)
def short_history(monkeypatch):
    monkeypatch.setattr(daily, "_START", dict.fromkeys(daily._START, date(2026, 12, 14)))


def test_batch_is_consumed_by_vercel_without_direct_fred_requests(tmp_path, monkeypatch):
    raw = archive()
    fetched = []

    def build(request):
        if str(request.url) == MIRROR:
            return httpx.Response(404)
        fetched.append(request.url.params["id"].split(","))
        return httpx.Response(200, content=raw)

    with httpx.Client(transport=httpx.MockTransport(build)) as client:
        published = daily.build_daily(client, NOW, tmp_path)
    assert published and not published.fallback
    assert published.observations == dict.fromkeys(daily._START, NOW.date())
    assert fetched == [list(daily._START)]

    monkeypatch.setenv("VANE_SERVERLESS", "1")
    cache = DiskCache(tmp_path)
    service = MarketService(cache)

    def hosted(request):
        assert request.url.host != "fred.stlouisfed.org"
        if str(request.url) == MIRROR:
            return httpx.Response(200, content=(tmp_path / daily.DAILY_FILE).read_bytes())
        return httpx.Response(503)  # Original publishers unavailable.

    with httpx.Client(transport=httpx.MockTransport(hosted)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        values = {}
        for info in INDICATORS:
            if info.provider == "fred":
                source, rows, warning = service._published_series(info, client, NOW)
                assert source == info and warning is None
                values[source.symbol] = rows[-1][1]
        assert values == {"VIXCLS": 25, "VXNCLS": 32, "DGS10": 4.2, "T10Y2Y": -0.1, "EFFR": 4.5}
        assert treasury_rates(cache, NOW)[-1] == {"date": "2026-12-16", "value": 4.3}


@pytest.mark.parametrize("bad", [b"blocked", archive(middle="NaN"), archive(middle="."), archive(last="2026-12-17")])
def test_bad_or_truncated_batch_keeps_prior_publication(tmp_path, bad):
    saved = archive()
    with httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=saved if str(request.url) == MIRROR else bad)
    )) as client:
        published = daily.build_daily(client, NOW, tmp_path)
    assert published and published.fallback
    assert published.observations["DGS3MO"] == NOW.date()
    assert (tmp_path / daily.DAILY_FILE).read_bytes() == saved


def test_invalid_or_expired_data_never_published_as_current(tmp_path):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=archive()))) as client:
        stale = NOW + timedelta(days=8)
        assert not daily.build_daily(client, stale, tmp_path)
        assert not (tmp_path / daily.DAILY_FILE).exists()
        with pytest.raises(ValueError, match="Incomplete DGS3MO"):
            daily.daily_history(client, "DGS3MO", stale.date())
