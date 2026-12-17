"""Build the entire GitHub Pages site in one directory, ready for atomic publication."""

import argparse
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep

import httpx

from backend.cache import atomic_write
from backend.calendars.backup import load_backup
from backend.calendars.economic import build_claims_schedule
from backend.feed_http import calendar_client, market_client
from backend.market import macro, vxo
from backend.market.fred_daily import build_daily
from scripts.build_bls_calendar import build as build_bls

log = logging.getLogger(__name__)


def build_macro(client: httpx.Client, now: datetime) -> macro.MacroSnapshot:
    try:
        saved = macro.published_macro(client, now)
    except (httpx.HTTPError, ValueError):
        saved = None
    try:
        fresh = macro.download_macro(client, now)
        macro.check_update(fresh, saved)
        return fresh
    except macro.FETCH_ERRORS as exc:
        if saved is None:
            raise RuntimeError("No validated macro history. Leaving the previous site intact.") from exc
        log.warning("Keeping macro data from %s (%s).", saved.as_of, type(exc).__name__)
        return saved.model_copy(update={"stale": True})


def build(output: Path, now: datetime, *, refresh_bls: bool) -> None:
    # Pages replaces the previous deployment, including files the current job omits.
    output.mkdir(parents=True, exist_ok=False)
    calendar = calendar_client.get()
    client = market_client.get()
    schedule = None if refresh_bls else load_backup(now, calendar)
    if schedule is None or now - schedule.fetched_at >= timedelta(days=7):
        schedule = build_bls(calendar, now)
    if schedule is None:
        raise RuntimeError("No verified BLS schedule. Leaving the previous site intact.")
    atomic_write(output / "bls-calendar.json", (schedule.model_dump_json(indent=2) + "\n").encode())

    current = build_macro(client, now)
    atomic_write(output / macro.MACRO_FILE, current.model_dump_json().encode())
    # The VXO archive ended in 1989. Republish it without repeatedly fetching FRED.
    try:
        rows = vxo.download_vxo(client, published=True)
    except (httpx.HTTPError, ValueError):
        sleep(1)
        rows = vxo.download_vxo(client, published=False)
    atomic_write(output / vxo.VXO_FILE, vxo.vxo_csv(rows))

    # Space out FRED downloads. Both optional feeds have other official publishers.
    sleep(1)
    if not build_daily(client, now, output):
        log.warning("No recent daily archive. Keeping the official publisher fallbacks.")
    sleep(1)
    claims = build_claims_schedule(calendar, now)
    if claims:
        atomic_write(output / "fred-claims.json", claims.model_dump_json().encode())
    else:
        log.warning("No current claims schedule. Using the New York Fed calendar.")
    atomic_write(output / "index.html", Path(__file__).with_name("sources.html").read_bytes())
    print(f"Verified BLS {schedule.fetched_at.isoformat()}, macro {current.as_of.isoformat()}, {len(rows)} VXO closes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the verified files")
    parser.add_argument("--refresh-bls", action="store_true")
    args = parser.parse_args()
    build(args.output, datetime.now(UTC), refresh_bls=args.refresh_bls)
