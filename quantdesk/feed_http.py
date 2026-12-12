"""Lazy, process-wide HTTP clients for the dashboard's public data feeds."""

import atexit
from threading import Lock

import httpx

from quantdesk import USER_AGENT


class _FeedClient:
    def __init__(self, user_agent: str):
        self._user_agent = user_agent
        self._lock = Lock()
        self._client: httpx.Client | None = None

    def get(self) -> httpx.Client:
        # Only creation needs serialization. HTTPX can serve concurrent workers.
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(
                    timeout=6, follow_redirects=True, headers={"User-Agent": self._user_agent},
                )
            return self._client

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None


market_client = _FeedClient(f"{USER_AGENT} market overview")
calendar_client = _FeedClient(f"{USER_AGENT} local research calendar")


@atexit.register  # CLI refreshes and direct service calls have no FastAPI lifespan.
def close_feed_clients() -> None:
    try:
        market_client.close()
    finally:
        calendar_client.close()
