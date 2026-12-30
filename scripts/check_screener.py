"""Exercise the local API and count non-null observations, without exporting any security data."""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
from backend.main import app
from backend.market.sessions import EASTERN
from .build_screener_catalog import TRACKER, SCENARIOS, CREDIT, SURVEY


def follow_up(entries):
    """Keep the original cohort fixed even when more filters gain sources."""
    cohort = TRACKER.with_name("initial-imports.txt").read_text(encoding="utf-8").splitlines()
    by_id = {e["audit_id"]: e for e in entries}
    assert len(set(cohort)) == len(cohort) == 82
    for audit_id in cohort:
        e = by_id[audit_id]
        key = e["key"]
        if e["implementation"] == "Import only":
            route = "No verified source"
        elif key in SCENARIOS:
            route = "Vane scenario"
        elif key in CREDIT or key in SURVEY or key in {"S019", "S120"}:
            route = "Fetched or calculated from public data"
        else:
            route = "Maintainer-reviewed lookup"
        yield {"route": route, **e}


def check(client, asset: str, refresh: bool, fund: str = "") -> tuple[dict, Counter]:
    params = {"asset": asset, "refresh": refresh}
    if asset != "bond":
        # Keep this historical five-list QA measurement reproducible even as listings change.
        params["symbols"] = TRACKER.with_name(f"reference-{asset}s.txt").read_text(encoding="utf-8").strip()
    if fund:
        params["fund"] = fund
    snapshot = client.get("/api/screener", params=params).raise_for_status().json()
    assert snapshot["asset"] == asset and snapshot["rows"]
    rows = {r["symbol"]: r for r in snapshot["rows"]}
    assert len(rows) == len(snapshot["rows"])
    warnings = list(snapshot["warnings"])
    if snapshot["stale"]:
        raise RuntimeError(f"Stale {asset} snapshot")
    if asset != "bond":
        for row in rows.values():
            row["metrics"]["S075"] = row.get("pattern")
        offset = 0
        while offset is not None:
            response = client.get("/api/screener/details", params={
                **params, "as_of": snapshot["as_of"], "offset": offset,
            }).raise_for_status().json()
            assert response["asset"] == asset and response["as_of"] == snapshot["as_of"]
            for symbol, item in response["items"].items():
                rows[symbol]["metrics"].update(item["metrics"])
                if item["missing"] or item.get("cached"):
                    warnings.append((symbol, item["missing"], item.get("cached", False)))
            assert response["next"] is None or response["next"] > offset
            offset = response["next"]
    counts = Counter(k for r in rows.values() for k, v in r["metrics"].items() if v is not None)
    print(fund or asset, snapshot["as_of"], len(rows), "rows", warnings)
    return snapshot, counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Bypass the ordinary daily cache")
    parser.add_argument("--csv", type=Path, help="Optional destination for counts and filter definitions")
    args = parser.parse_args()
    with TRACKER.open(encoding="utf-8") as source:
        entries = list(csv.DictReader(source))
    assert len(entries) == 491
    with TestClient(app) as client:
        for asset in ("stock", "etf", "bond"):
            snapshot, counts = check(client, asset, args.refresh)
            holdings = {fund: check(client, "bond", args.refresh, fund)
                        for fund in ("LQD", "HYG")} if asset == "bond" else {}
            mapped, empty = [], []
            for entry in entries:
                if entry["asset"].lower() != asset:
                    continue
                key = entry["key"] if entry["implementation"] in {"Daily", "Mapped"} else ""
                entry.update(checked=datetime.now(EASTERN).date().isoformat(),
                             as_of=snapshot["as_of"], returned=len(snapshot["rows"]),
                             populated=counts[key] if key else "")
                for fund, (report, observations) in holdings.items():
                    entry[fund + "_as_of"] = report["as_of"]
                    entry[fund + "_returned"] = len(report["rows"])
                    entry[fund + "_populated"] = observations[key] if key else ""
                if key:
                    mapped.append(key)
                    if not counts[key] and not any(c[key] for _, c in holdings.values()):
                        empty.append(key)
            print(len(mapped), "mapped,", len(mapped) - len(empty), "observed. No observations", empty)
    if args.csv:
        with args.csv.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, list(entries[-1]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(entries)
        cohort = list(follow_up(entries))
        print("Original 82:", Counter(e["route"] for e in cohort))
        path = args.csv.with_name("follow-up.csv")
        if path == args.csv:
            raise ValueError("Choose a coverage filename other than follow-up.csv")
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, list(cohort[-1]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(cohort)


if __name__ == "__main__":
    main()
