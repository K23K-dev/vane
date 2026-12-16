from datetime import date, timedelta

import httpx

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.vxo import _closes, vxo_history


def test_vxo_uses_only_valid_pre_1990_closes():
    payload = b"""observation_date,VXOCLS
1990-01-02,20.07
1989-12-29,17.39
1987-10-19,150.19
1987-10-19,150.19
1986-01-02,18.07
1986-01-04,10.00
1987-10-20,
1987-10-21,NaN
1987-10-22,0
1987-10-23,-1
1985-12-31,18.80
"""
    assert _closes(payload) == [
        (date(1986, 1, 2), 18.07), (date(1987, 10, 19), 150.19), (date(1989, 12, 29), 17.39),
    ]


def test_vxo_recovers_after_source_failure_and_reuses_complete_archive(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    first = date(1986, 1, 2)
    days = (first + timedelta(days=i) for i in range((date(1990, 1, 1) - first).days))
    full = "observation_date,VXOCLS\n" + "".join(f"{day},20\n" for day in days if day.weekday() < 5)
    responses = iter([
        httpx.Response(503),
        httpx.Response(200, text="observation_date,VIXCLS\n1987-10-19,150.19"),
        httpx.Response(200, text="observation_date,VXOCLS\n1986-01-02,18.07"),
        httpx.Response(200, text=full),
    ])

    def respond(request):
        assert request.url.params["id"] == "VXOCLS"
        assert request.url.params["coed"] == "1989-12-31"
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        assert vxo_history(cache) == []
        assert vxo_history(cache) == []
        assert vxo_history(cache) == []
        history = vxo_history(cache)
        assert history[0][0] == first
        assert history[-1][0] == date(1989, 12, 29)
        assert vxo_history(cache) == history
