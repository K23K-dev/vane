"""The sole Vercel Python Function. Vite assets are served by the CDN."""

import os

from yfinance import set_tz_cache_location

from quantdesk.settings import Settings


def _create_app():
    # Configure writable serverless caches before importing the desktop app.
    os.environ["QUANTDESK_SERVERLESS"] = "1"
    set_tz_cache_location(str(Settings.from_env().cache_dir / "yfinance"))

    from quantdesk.app import app as dashboard
    from quantdesk.vercel_api import create_hosted_app

    return create_hosted_app(dashboard)


app = _create_app()
