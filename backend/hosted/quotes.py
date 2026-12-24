"""Optional, regional Vercel cache for private quote feeds."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, datetime
from functools import lru_cache

log = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _runtime(feed: str, environment: str):
    from vercel.cache import RuntimeCache

    # Keep preview workers and production in separate namespaces.
    return RuntimeCache(namespace=f"vane-{feed}-v1-{environment}", strict=True)


class QuoteCache:
    # The SDK's normal timeout is longer than the dashboard's entire deadline.
    # Preserve the request context and always fall back to the regular feed.
    _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="quote-cache")

    def __init__(self, feed: str = "yahoo"):
        self._feed = feed

    def _call(self, operation: str, key: str | datetime, *args):
        if isinstance(key, datetime):
            key = key.astimezone(UTC).isoformat()
        environment = os.getenv("VERCEL_ENV", "development")

        def execute():
            return getattr(_runtime(self._feed, environment), operation)(key, *args)

        try:
            job = self._pool.submit(copy_context().run, execute)
            return job.result(timeout=0.1)
        except TimeoutError:
            job.cancel()
            return None
        except Exception as exc:
            log.debug("Optional quote cache %s failed (%s)", operation, type(exc).__name__)
            return None

    def get(self, key: str | datetime) -> object | None:
        return self._call("get", key)

    def set(self, key: str | datetime, value: str | dict, *, ttl: int) -> None:
        self._call("set", key, value, {"ttl": ttl})
