"""Check deployed snapshots from Actions without triggering a refresh."""

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from http.client import HTTPException, HTTPSConnection

REQUIRED = {
    "spy", "qqq", "spx", "vix", "vxn", "cape", "margin_debt", "sector_breadth",
    "calendar", "earnings", "btc", "crypto_fear_greed", "pages",
    "file.summary", "file.spy", "file.qqq", "file.spx",
}
BACKUPS = {"pages.fred_daily", "pages.claims"}


def inspect_report(report: dict, now: datetime) -> bool:
    feeds = report["feeds"]
    checked = datetime.fromisoformat(report["checked_at"])
    if report["status"] not in {"ok", "degraded"} or abs(now - checked) > timedelta(minutes=10):
        raise ValueError("Outdated health report")
    if not REQUIRED.issubset(feeds):
        raise ValueError("Incomplete health report")

    failed = False
    for name, feed in feeds.items():
        status = feed["status"]
        dated = bool(feed.get("as_of"))
        if status in {"ok", "fixed"} and dated:
            continue
        advisory = name in BACKUPS or (status == "fallback" and dated)
        if not advisory:
            failed = True
        message = f"{name} {status}. Latest {feed.get('as_of') or 'unavailable'}."
        if feed.get("expected"):
            message += f" Expected {feed['expected']}."
        if feed.get("lagging"):
            message += " Lagging " + ", ".join(feed["lagging"]) + "."
        # Only single-line status messages belong in the public workflow log.
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{'warning' if advisory else 'error'} title=Vane data freshness::{message}")
    print(f"Checked {len(feeds)} published feeds at {checked.isoformat()}.")
    return not failed


def main() -> int:
    token = os.getenv("VANE_HEALTH_TOKEN")
    if not token:
        print("::error::VANE_HEALTH_TOKEN is missing.")
        return 1
    # Never forward the bearer token to a redirect or print an upstream response.
    connection = HTTPSConnection("vane.k23k.dev", timeout=30)
    try:
        connection.request("GET", "/api/health/data", headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        if response.status != 200:
            print(f"::error::Vane health check returned HTTP {response.status}.")
            return 1
        report = json.loads(response.read(128 * 1024))
        return 0 if inspect_report(report, datetime.now(UTC)) else 1
    except (HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError):
        print("::error::Could not read a current Vane data health report.")
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
