from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from quantdesk.cache import DiskCache
from quantdesk.errors import UpstreamDataError
from quantdesk.sec.client import SecClient

URL = "https://www.sec.gov/example"


def response_with_retry_after(value: str) -> httpx.Response:
    request = httpx.Request("GET", URL)
    return httpx.Response(429, headers={"Retry-After": value}, request=request)


def test_short_numeric_retry_after_is_honored(tmp_path, monkeypatch) -> None:
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, content=b"ok"),
        ]
    )
    transport = httpx.MockTransport(lambda request: next(responses))
    sleeps: list[float] = []
    monkeypatch.setattr("quantdesk.sec.client.time.sleep", sleeps.append)
    client = SecClient(
        cache=DiskCache(tmp_path),
        user_agent="QuantDesk test@example.com",
        max_attempts=2,
        transport=transport,
    )

    try:
        result = client.get_bytes(URL, namespace="sec", max_age_seconds=None)
    finally:
        client.close()

    assert result == b"ok"
    assert sleeps[0] == 2.0


def test_long_numeric_retry_after_fails_without_sleeping(tmp_path, monkeypatch) -> None:
    request_count = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(429, headers={"Retry-After": "120"})

    sleeps: list[float] = []
    monkeypatch.setattr("quantdesk.sec.client.time.sleep", sleeps.append)
    client = SecClient(
        cache=DiskCache(tmp_path),
        user_agent="QuantDesk test@example.com",
        max_attempts=4,
        transport=httpx.MockTransport(respond),
    )

    try:
        with pytest.raises(
            UpstreamDataError, match=r"wait 120 seconds.*try again later"
        ):
            client.get_bytes(URL, namespace="sec", max_age_seconds=None)
    finally:
        client.close()

    assert request_count == 1
    assert sleeps == []


def test_http_date_retry_after_uses_supplied_current_time() -> None:
    now = datetime(2026, 8, 9, 12, 0, tzinfo=UTC)
    retry_at = now + timedelta(seconds=12)
    response = response_with_retry_after(retry_at.strftime("%a, %d %b %Y %H:%M:%S GMT"))

    assert SecClient._retry_delay(response, attempt=0, now=now) == 12.0


def test_long_http_date_retry_after_fails_deterministically() -> None:
    now = datetime(2026, 8, 9, 12, 0, tzinfo=UTC)
    retry_at = now + timedelta(minutes=5)
    response = response_with_retry_after(retry_at.strftime("%a, %d %b %Y %H:%M:%S GMT"))

    with pytest.raises(UpstreamDataError, match=r"wait 300 seconds.*not retried early"):
        SecClient._retry_delay(response, attempt=0, now=now)


def test_http_403_has_actionable_user_agent_message(tmp_path) -> None:
    client = SecClient(
        cache=DiskCache(tmp_path),
        user_agent="QuantDesk test@example.com",
        transport=httpx.MockTransport(lambda request: httpx.Response(403)),
    )

    try:
        with pytest.raises(UpstreamDataError) as error:
            client.get_bytes(URL, namespace="sec", max_age_seconds=None)
    finally:
        client.close()

    message = str(error.value)
    assert "HTTP 403" in message
    assert "SEC_USER_AGENT" in message
    assert "fair-access" in message


def test_uncached_read_bypasses_and_does_not_replace_disk_cache(tmp_path) -> None:
    cache = DiskCache(tmp_path)
    cache.put_bytes("mutable", URL, b"independently-stale-page")
    request_count = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(200, content=b"fresh-page")

    client = SecClient(
        cache=cache,
        user_agent="QuantDesk test@example.com",
        transport=httpx.MockTransport(respond),
    )

    try:
        result = client.get_bytes_uncached(URL)
    finally:
        client.close()

    assert result == b"fresh-page"
    assert request_count == 1
    assert (
        cache.get_bytes("mutable", URL, max_age_seconds=None)
        == b"independently-stale-page"
    )
