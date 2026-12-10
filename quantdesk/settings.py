from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import gettempdir
from dotenv import dotenv_values


def is_serverless() -> bool:
    return os.environ.get("QUANTDESK_SERVERLESS") == "1"


def is_hosted() -> bool:
    return is_serverless() or os.environ.get("QUANTDESK_HOSTED", "").strip().lower() in {"1", "true", "yes", "on"}


def option_quote_token() -> str:
    """Read on demand so local quote setup also works in a running server."""
    value = os.environ.get("OPC_API_KEY")
    if not value and not is_serverless():
        config = Path(__file__).resolve().parents[1] / ".env"
        value = dotenv_values(config, interpolate=False).get("OPC_API_KEY")
    return (value or "").strip()


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    cache_dir: Path
    sec_user_agent: str
    sec_requests_per_second: float
    sec_timeout_seconds: float
    sec_max_attempts: int
    price_cache_seconds: int
    mapping_cache_seconds: int
    submissions_cache_seconds: int
    max_form4_filings: int

    @classmethod
    def from_env(cls) -> "Settings":
        project_root = Path(__file__).resolve().parents[1]
        default_cache = Path(gettempdir()) / "disclosed" / "cache" if is_serverless() else project_root / "data" / "cache"
        cache_dir = Path(os.environ.get("QUANTDESK_CACHE_DIR", default_cache)).expanduser()
        return cls(
            cache_dir=cache_dir,
            sec_user_agent=os.environ.get(
                "SEC_USER_AGENT",
                "Disclosed/0.1 local-research "
                "(set SEC_USER_AGENT with contact details)",
            ).strip(),
            sec_requests_per_second=min(
                9.0, max(0.5, float(os.environ.get("SEC_REQUESTS_PER_SECOND", "8")))
            ),
            sec_timeout_seconds=max(
                5.0, float(os.environ.get("SEC_TIMEOUT_SECONDS", "20"))
            ),
            sec_max_attempts=max(1, int(os.environ.get("SEC_MAX_ATTEMPTS", "4"))),
            price_cache_seconds=max(
                60, int(os.environ.get("PRICE_CACHE_SECONDS", "14400"))
            ),
            mapping_cache_seconds=max(
                300, int(os.environ.get("MAPPING_CACHE_SECONDS", "86400"))
            ),
            submissions_cache_seconds=max(
                60, int(os.environ.get("SUBMISSIONS_CACHE_SECONDS", "21600"))
            ),
            max_form4_filings=max(1, int(os.environ.get("MAX_FORM4_FILINGS", "750"))),
        )
