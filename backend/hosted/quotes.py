"""Small, optional Vercel cache for the private Yahoo feed."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, datetime
from functools import lru_cache

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _runtime():
    from vercel.cache import RuntimeCache

    # Keep preview workers and production in separate namespaces.
    environment = os.getenv("VERCEL_ENV", "development")
    return RuntimeCache(namespace=f"vane-yahoo-v1-{environment}", strict=True)


class QuoteCache:
    # The SDK's normal timeout is longer than the dashboard's entire deadline.
    # Preserve the request context and always fall back to the regular feed.
    _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="quote-cache")

    def _call(self, operation: str, slot: datetime, *args):
        key = slot.astimezone(UTC).isoformat()

        def execute():
            return getattr(_runtime(), operation)(key, *args)

        try:
            job = self._pool.submit(copy_context().run, execute)
            return job.result(timeout=0.1)
        except TimeoutError:
            job.cancel()
            return None
        except Exception as exc:
            log.debug("Optional quote cache %s failed (%s)", operation, type(exc).__name__)
            return None

    def get(self, slot: datetime) -> str | None:
        value = self._call("get", slot)
        return value if isinstance(value, str) else None

    def set(self, slot: datetime, value: str, *, ttl: int) -> None:
        self._call("set", slot, value, {"ttl": ttl})
