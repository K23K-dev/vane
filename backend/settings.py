from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import gettempdir

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PAGES_URL = "https://k23k-dev.github.io/vane"


def is_serverless() -> bool:
    return os.environ.get("VANE_SERVERLESS") == "1" or os.environ.get("VERCEL") == "1"


def is_hosted() -> bool:
    return is_serverless() or os.environ.get("VANE_HOSTED", "").strip().lower() in {"1", "true", "yes", "on"}


def _quote_token(name: str) -> str:
    """Read on demand so local quote setup also works in a running server."""
    value = os.environ.get(name)
    if not value and not is_serverless():
        config = PROJECT_ROOT / ".env"
        try:
            value = dotenv_values(config, interpolate=False).get(name)
        except (OSError, UnicodeError):
            return ""
    return (value or "").strip()


def option_quote_token() -> str:
    return _quote_token("OPC_API_KEY")


def tiingo_token() -> str:
    return "" if is_hosted() else _quote_token("TIINGO_API_KEY")


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    cache_dir: Path
    price_cache_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        default_cache = Path(gettempdir()) / "disclosed" / "cache" if is_serverless() else PROJECT_ROOT / "data" / "cache"
        cache_dir = Path(os.environ.get("VANE_CACHE_DIR", default_cache)).expanduser()
        return cls(
            cache_dir=cache_dir,
            price_cache_seconds=max(
                60, int(os.environ.get("PRICE_CACHE_SECONDS", "14400"))
            ),
        )
