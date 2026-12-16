from datetime import UTC, datetime, timedelta

import httpx
import pytest

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.crypto_sentiment import FEED, crypto_sentiment
from backend.market.indicators import EASTERN

SATURDAY = datetime(2026, 12, 12, tzinfo=UTC)


def reading(day, value, rating):
    return {
        "timestamp": str(int(day.timestamp())),
        "value": value,
        "value_classification": rating,
    }


@pytest.fixture
def feed(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    responses = []

    def respond(request):
        assert str(request.url) == FEED
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        yield cache, responses


def test_published_ratings_and_full_utc_history(feed):
    cache, responses = feed
    first = datetime(2018, 2, 1, tzinfo=UTC)
    yesterday = SATURDAY - timedelta(days=1)
    responses.append(httpx.Response(200, json={"data": [
        reading(SATURDAY, "25", "  Extreme Fear "),
        reading(SATURDAY + timedelta(days=1), "66", "Greed"),
        reading(yesterday, "23", "Fear"),
        reading(yesterday, False, "Fear"),
        reading(yesterday, "NaN", "Fear"),
        reading(yesterday, "19", "Unknown"),
        reading(yesterday, "-1", "Fear"),
        reading(yesterday, "101", "Greed"),
        reading(first, "30", "Fear"),
        {"timestamp": "999999999999999999999", "value": 1, "value_classification": "Fear"},
        None,
    ]}))
    indicator = crypto_sentiment(cache, now=SATURDAY.astimezone(EASTERN))
    assert indicator.id == "crypto_fear_greed"
    assert indicator.source == "Alternative.me"
    assert indicator.as_of == SATURDAY.date()
    assert indicator.rating == "extreme fear" and indicator.value == 25
    assert indicator.change == 2 and indicator.change_pct is None
    assert [p.date for p in indicator.history] == [first.date(), yesterday.date(), SATURDAY.date()]
    assert crypto_sentiment(cache, now=SATURDAY + timedelta(hours=23)) == indicator


def test_midnight_refresh_extends_saved_history_and_keeps_gaps(feed):
    cache, responses = feed
    friday = SATURDAY - timedelta(days=1)
    monday = SATURDAY + timedelta(days=2)
    for day, score in [(friday, "50"), (SATURDAY, "45"), (monday, "48")]:
        responses.append(httpx.Response(200, json={"data": [reading(day, score, "Neutral")]}))
    assert crypto_sentiment(cache, now=SATURDAY - timedelta(seconds=1)).value == 50
    assert crypto_sentiment(cache, now=SATURDAY).change == -5
    result = crypto_sentiment(cache, now=monday)
    assert [p.value for p in result.history] == [50, 45, 48]
    assert result.change is None


def test_outages_use_only_recent_dated_observations(feed):
    cache, responses = feed
    tomorrow = SATURDAY + timedelta(days=1)
    responses.extend([
        httpx.Response(200, json={"data": [reading(SATURDAY, "0", "Extreme Fear")]}),
        httpx.Response(200, json={"metadata": {"error": "failed"}, "data": [reading(tomorrow, 80, "Greed")]}),
        httpx.Response(200, text="<html>"),
        httpx.Response(503),
    ])
    saved = crypto_sentiment(cache, now=SATURDAY)
    assert saved.value == 0
    assert crypto_sentiment(cache, now=tomorrow) == saved
    assert crypto_sentiment(cache, now=SATURDAY + timedelta(days=2)) == saved
    missing = crypto_sentiment(cache, now=SATURDAY + timedelta(days=3))
    assert missing.value is missing.rating is missing.as_of is None
    assert not missing.history
