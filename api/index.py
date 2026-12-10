"""The sole Vercel Python Function. Vite assets are served by the CDN."""

import os

# Set this before loading the desktop API, including when running this entrypoint locally.
os.environ["QUANTDESK_SERVERLESS"] = "1"

from yfinance import set_tz_cache_location

from quantdesk.settings import Settings

set_tz_cache_location(str(Settings.from_env().cache_dir / "yfinance"))

from quantdesk.app import app as dashboard
from quantdesk.vercel_api import create_hosted_app

app = create_hosted_app(dashboard)
