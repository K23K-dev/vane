"""Shared Yahoo request budget for the two per-ticker screener feeds."""

import time
from threading import Lock

from yfinance.data import YfData
from yfinance.exceptions import YFRateLimitError

_gate = Lock()
_next_request = 0.0
_retry_after = 0.0


def get_json(url: str, *, params: dict, timeout: int) -> dict:
    global _next_request, _retry_after
    # Space request starts across both endpoints without serializing network I/O.
    with _gate:
        now = time.monotonic()
        if now < _retry_after:
            raise YFRateLimitError()
        if now < _next_request:
            time.sleep(_next_request - now)
        _next_request = time.monotonic() + 0.4
    try:
        return YfData().get_raw_json(url, params=params, timeout=timeout)
    except YFRateLimitError:
        with _gate:
            _retry_after = time.monotonic() + 300
        raise
