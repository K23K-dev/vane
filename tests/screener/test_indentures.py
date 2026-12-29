"""No network access needed for the individually reviewed SEC offering terms."""
from datetime import date
from copy import deepcopy

import pytest

from backend.screener.indentures import FIELDS, _INDEX, _OFFERINGS, add_terms


def holding(name="APPLE INC", issue="2025-05-12", coupon=4.75, mat="2035-05-12", stamp="2026-12-28"):
    return {"name": name, "metrics": {
        "B932": name, "B933": issue, "B082": coupon, "B015": mat,
        "B013": "USD", "B931": "LQD", "B920": stamp,
    }}


def report(*rows, day="2026-12-28"):
    return dict(scope="LQD", asset="bond", as_of=day, rows=list(rows))


def test_all_offerings_are_exact_and_dated():
    assert len(_INDEX) == sum(len(series) for _, _, _, series in _OFFERINGS) == 53
    raw = report(*(holding(*identity) for identity in _INDEX))
    before = deepcopy(raw)
    data = add_terms(raw)
    assert raw == before
    assert add_terms(data) == data
    for row in data["rows"]:
        m = row["metrics"]
        assert m["B936"].startswith("https://www.sec.gov/Archives/edgar/data/")
        assert m["B106"] == "Senior" and m["B102"] == 0 and m["B104"] == 1 and m["B093"] == 1
        assert m["B933"] < m["B094"] < m["B098"] < m["B015"]
        assert (date.fromisoformat(m["B098"]) - date.fromisoformat(m["B094"])).days == 1
        assert m["B099"] == 100 and "B096" not in m
        assert 5 <= m["B095"] <= 25 and "Continuous" in m["B086"]
    assert sum("B108" in row["metrics"] for row in data["rows"]) == 31
    assert all(any(key in row["metrics"] for row in data["rows"]) for key in FIELDS)


def test_distinct_terms_and_explicit_sinking_fund_only():
    data = add_terms(report(holding(), holding("AMAZON.COM INC", "2026-07-09", 6.25, "2066-07-09"),
                            holding("MICROSOFT CORPORATION", "2026-11-04", 5.2, "2031-11-03")))
    apple, amazon, ms = [r["metrics"] for r in data["rows"]]
    assert apple["B095"] == 10 and apple["B098"] == "2035-02-12" and "B108" not in apple
    assert amazon["B095"] == 20 and amazon["B098"] == "2066-01-09"
    assert ms["B098"] == "2031-10-03" and ms["B108"] == amazon["B108"] == 0
    assert ms["B088"] == apple["B088"] != amazon["B088"]


@pytest.mark.parametrize("day", ["2035-02-12", "2035-02-13"])
def test_roll_off_at_par_transition(day):
    m = add_terms(report(holding(stamp=day), day=day))["rows"][0]["metrics"]
    assert "B095" not in m and "B094" not in m and not m["B093"]
    assert ("B098" in m) == (day == "2035-02-12")
    assert m["B099"] == 100 and m["B104"] == 1


@pytest.mark.parametrize("key,value", [
    ("B932", "APPLE"), ("B920", "2026-12-27"), ("B931", "HYG"), ("B933", "2025-05-11"),
    ("B082", 4.751), ("B015", "2035-05-13"), ("B013", "EUR"),
])
def test_mismatches_rejected(key, value):
    row = holding()
    row["metrics"][key] = value
    assert add_terms(report(row)) == report(row)


def test_ambiguous_rounded_and_expired_are_unmatched():
    raw = report(holding(), holding(), holding("APPLE INC", "2021-02-08", 2.38, "2041-02-08"))
    assert add_terms(raw) == raw
    for day in ("2025-05-11", "2035-05-12"):
        sample = report(holding(stamp=day), day=day)
        assert add_terms(sample) == sample

def test_issue_specific_guarantees_and_green_designations():
    from backend.screener.support import _GREEN, GUARANTEES
    positions = [holding(*k) for k in (*GUARANTEES, *_GREEN)]
    source = report(*positions)
    output = add_terms(source)["rows"]
    assert len(output) == 6
    assert [r["metrics"]["B095"] for r in output[:4]] == [15, 15, 15, 20]
    assert [r["metrics"]["B098"] for r in output[:4]] == ["2035-08-15", "2055-07-15", "2035-11-15", "2055-08-15"]
    for position in output[:4]:
        assert "B088" not in position["metrics"]
        m = position["metrics"]
        assert m["B089"] == 1 and m["B059"] == "T-Mobile US, Inc." and "subsidiary" in m["B090"]
        assert m["B103"] == 0 and m["B108"] == 0 and "B109" not in m
        assert m["B936"].startswith("https://www.sec.gov/")
    for position in output[4:]:
        m = position["metrics"]
        assert m["B109"] == "Green bond" and "B089" not in m
        assert m["B937"].startswith("https://www.verizon.com/")
    for row in positions:
        pair = report(row, row)
        assert add_terms(pair) == pair
        row["metrics"]["B082"] += 0.01
    assert add_terms(source) == source
