"""As-filed SEC Company Facts annual inputs for an offline screen replay.

Accepts 10-K records with standard US-GAAP items. Current debt is DebtCurrent
or disclosed current maturities plus available short-term borrowings. Debt and
invested capital are approximate. Where unavailable, operating cash flow uses
continuing operations, capex uses productive assets, and equity includes
non-controlling interests. Shares use the annual basic average if point-in-time
shares are unavailable or inconsistent, as indicated by share_basis.

This script does not download data. Call company_history() with an SEC
Company Facts JSON object per symbol and store the resulting mapping in
statements.json. Only unamended 10-Ks and their original fiscal years qualify.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from quantdesk.screener.filings import history


def company_history(payload: dict) -> list[dict]:
    return history(
        {**row, "start": row.get("start"), "item": tag, "val_text": row["val"], "unit_type": unit}
        for tag, entry in payload["facts"]["us-gaap"].items()
        for unit, records in entry["units"].items()
        for row in records
    )


def load_history(directory: Path) -> dict[str, list[dict]]:
    return json.loads((directory / "statements.json").read_text())


def annual_asof(rows: list[dict], as_of: str, splits: dict[str, float]) -> list[dict]:
    """Use fiscal filings published before review, shares in review-date units."""
    years = [dict(r) for r in rows if r["filed"] < as_of][-4:]
    ends = [date.fromisoformat(row["end"]) for row in years]
    if len(ends) != 4 or (date.fromisoformat(as_of) - ends[-1]).days > 550:
        return []
    if any(not 330 <= (b - a).days <= 400 for a, b in zip(ends, ends[1:])):
        return []
    for row in years:
        for day, ratio in splits.items():
            if ratio > 0 and ratio != 1 and row["end"] < day <= as_of:
                # A split between the balance sheet and the filing could
                # already be reflected in reported shares.
                if day <= row["filed"]:
                    row["shares"] = None
                elif row["shares"] is not None:
                    row["shares"] *= ratio
    return years
