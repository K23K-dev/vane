from __future__ import annotations

import email.utils
import json
import random
import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from quantdesk.cache import DiskCache
from quantdesk.errors import UpstreamDataError


class RequestRateLimiter:
    """Serialize SEC requests so the process stays below the fair-access ceiling."""

    def __init__(self, requests_per_second: float) -> None:
        self._minimum_interval = 1.0 / requests_per_second
        self._lock = threading.Lock()
        self._next_request_at = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next_request_at - now)
            if delay:
                time.sleep(delay)
            self._next_request_at = time.monotonic() + self._minimum_interval


class SecClient:
    _MAX_RETRY_AFTER_SECONDS = 30.0

    def __init__(
        self,
        *,
        cache: DiskCache,
        user_agent: str,
        requests_per_second: float = 8.0,
        timeout_seconds: float = 20.0,
        max_attempts: int = 4,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC_USER_AGENT must not be empty")
        self.cache = cache
        self.user_agent = user_agent
        self.max_attempts = max_attempts
        self._limiter = RequestRateLimiter(min(9.0, requests_per_second))
        self._client = httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            transport=transport,
            headers={
                "User-Agent": user_agent,
                "Accept-Encoding": "gzip, deflate",
                "Accept": "application/json, application/xml, text/xml, */*",
            },
        )

    def close(self) -> None:
        self._client.close()

    def get_bytes(
        self,
        url: str,
        *,
        namespace: str,
        max_age_seconds: float | None,
    ) -> bytes:
        cached = self.cache.get_bytes(namespace, url, max_age_seconds=max_age_seconds)
        if cached is not None:
            return cached

        payload = self._get_remote_bytes(url)
        self.cache.put_bytes(namespace, url, payload)
        return payload

    def get_bytes_uncached(self, url: str) -> bytes:
        """Read mutable SEC data without persisting an independently stale page."""
        return self._get_remote_bytes(url)

    def _get_remote_bytes(self, url: str) -> bytes:
        retryable = {429, 500, 502, 503, 504}
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            self._limiter.wait()
            try:
                response = self._client.get(url)
                if response.status_code not in retryable:
                    if response.is_error:
                        hint = (
                            " Check SEC_USER_AGENT and SEC fair-access compliance."
                            if response.status_code in {403, 429}
                            else ""
                        )
                        raise UpstreamDataError(
                            f"SEC rejected {url} with HTTP "
                            f"{response.status_code}.{hint}"
                        )
                    return response.content
                last_error = httpx.HTTPStatusError(
                    f"SEC returned {response.status_code}",
                    request=response.request,
                    response=response,
                )
                delay = self._retry_delay(response, attempt)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                delay = min(8.0, (2**attempt) + random.uniform(0.0, 0.25))

            if attempt + 1 < self.max_attempts:
                time.sleep(delay)

        raise UpstreamDataError(f"Unable to read SEC data from {url}") from last_error

    def get_json(
        self,
        url: str,
        *,
        namespace: str,
        max_age_seconds: float | None,
    ) -> Any:
        payload = self.get_bytes(
            url, namespace=namespace, max_age_seconds=max_age_seconds
        )
        try:
            return json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise UpstreamDataError(f"SEC returned invalid JSON from {url}") from exc

    @classmethod
    def _retry_delay(
        cls,
        response: httpx.Response,
        attempt: int,
        *,
        now: datetime | None = None,
    ) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            delay: float | None = None
            try:
                delay = max(0.0, float(retry_after))
            except ValueError:
                try:
                    retry_at = email.utils.parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=UTC)
                    current_time = now or datetime.now(UTC)
                    delay = max(
                        0.0,
                        (retry_at - current_time).total_seconds(),
                    )
                except (TypeError, ValueError):
                    pass

            if delay is not None:
                if delay > cls._MAX_RETRY_AFTER_SECONDS:
                    raise UpstreamDataError(
                        "SEC asked the client to wait "
                        f"{delay:.0f} seconds before retrying {response.request.url}. "
                        "The request was not retried early; try again later."
                    )
                return delay

        return min(8.0, (2**attempt) + random.uniform(0.0, 0.25))
