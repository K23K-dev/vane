"""Build the entire GitHub Pages site in one directory, ready for atomic publication."""

import argparse
import csv
import logging
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from time import sleep

import httpx

from backend.backtest import public as backtest
from backend.cache import atomic_write
from backend.calendars.backup import load_backup
from backend.calendars.economic import build_claims_schedule
from backend.feed_http import calendar_client, market_client
from backend.market import macro, vxo
from backend.market.fred_daily import build_daily
from backend.market.sessions import EASTERN, latest_close
from backend.settings import PAGES_URL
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


def build_backtest(client: httpx.Client, now: datetime, output: Path, tsp: Path | None) -> None:
    """Keep a failed or partial update from replacing more complete public history."""
    today = now.astimezone(EASTERN).date()
    expected = latest_close(now).date()
    text = backtest._BUNDLE.read_text(encoding="utf-8")
    funds = backtest.checked_funds(text, today)
    for published in (True, False):
        try:
            if published:
                candidate = client.get(f"{PAGES_URL}/{backtest.TSP_FILE}", timeout=6).raise_for_status().text
            elif tsp is not None:
                candidate = tsp.read_text(encoding="utf-8-sig")
            else:
                candidate = client.get(backtest._SOURCE, timeout=12).raise_for_status().text
            if candidate == text:
                continue
            current = backtest.checked_funds(candidate, today)
            for symbol, prices in funds.items():
                if not {p["date"] for p in prices} <= {p["date"] for p in current[symbol]}:
                    raise ValueError("TSP history lost observations")
            text, funds = candidate, current
        except (OSError, httpx.HTTPError, ValueError, csv.Error) as exc:
            log.warning("TSP %s unavailable (%s).", "backup" if published else "update", type(exc).__name__)
    atomic_write(output / backtest.TSP_FILE, text.encode())
    last = funds["TSP-C"][-1]["date"]
    if last < expected.isoformat():
        log.warning("TSP prices through %s. Waiting for %s.", last, expected)

    # DGS3MO is in the daily FRED archive. Treasury often posts first. Keep a
    # compact supplement overlapping the end of the bundled series (Dec 2026).
    rates = {}
    for published in (True, False):
        try:
            series = backtest.treasury_updates(client, today, published=published)
            updates = {day: rate for day, rate in series.items() if day >= date(2026, 1, 1)}
            dates = sorted(updates)
            if (not dates or dates[0] > date(2026, 1, 7) or not rates.keys() <= updates.keys()
                    or any((b - a).days > 7 for a, b in pairwise(dates))):
                raise ValueError("Incomplete Treasury observations")
            rates = updates
        except (httpx.HTTPError, ValueError, csv.Error) as exc:
            log.warning("Treasury %s unavailable (%s).", "backup" if published else "update", type(exc).__name__)
    if rates:
        body = "Date,3 Mo\n" + "".join(f"{day:%m/%d/%Y},{rates[day]}\n" for day in sorted(rates))
        atomic_write(output / backtest.YIELD_FILE, body.encode())
    if not rates or max(rates) < expected:
        log.warning("Waiting for Treasury yields through %s.", expected)


def build(output: Path, now: datetime, *, refresh_bls: bool, tsp: Path | None = None) -> None:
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
    build_backtest(client, now, output, tsp)
    atomic_write(output / "index.html", Path(__file__).with_name("sources.html").read_bytes())
    print(f"Verified BLS {schedule.fetched_at.isoformat()}, macro {current.as_of.isoformat()}, {len(rows)} VXO closes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the verified files")
    parser.add_argument("--refresh-bls", action="store_true")
    parser.add_argument("--tsp", type=Path, help="Downloaded TSP share price CSV")
    args = parser.parse_args()
    build(args.output, datetime.now(UTC), refresh_bls=args.refresh_bls, tsp=args.tsp)
