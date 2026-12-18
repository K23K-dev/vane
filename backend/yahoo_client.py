"""Import inside data loaders so the dashboard can start without pandas."""

from yfinance import Search, Ticker, set_tz_cache_location
from yfinance.data import YfData

from backend.settings import Settings, is_serverless

__all__ = ["Search", "Ticker", "YfData"]

# Module initialization runs once, before any worker can use the client.
if is_serverless():
    set_tz_cache_location(str(Settings.from_env().cache_dir / "yfinance"))
