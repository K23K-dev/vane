from datetime import date

import pytest

from backend.market.history_csv import official_rows, parse_reading, read_history_csv


def test_series_dates_missing_values_and_cape_history():
    csv = (
        "Date,PE10\n1871-01-01,\n2026-10-01,NaN\n2026-11-01,38.37\n"
        "2026-12-01,38.33\n2027-01-01,40\n"
    )
    assert read_history_csv(csv, "Date", "PE10", date(2026, 12, 9)) == [
        (date(2026, 11, 1), 38.37),
        (date(2026, 12, 1), 38.33),
    ]
    csv = "observation_date,T10Y2Y\n2026-12-01,-0.4\n2026-12-02,.\n2026-12-03,0\n"
    assert read_history_csv(csv, "observation_date", "T10Y2Y", date(2026, 12, 3)) == [
        (date(2026, 12, 1), -0.4),
        (date(2026, 12, 3), 0),
    ]


def test_history_keeps_the_last_finite_value_per_date_in_order():
    payload = (
        "Date,Value\n2026-12-02,2\n2026-12-01,1\ninvalid,5\n"
        "2026-12-02,3\n2026-12-02,inf\n2026-12-02,\n2026-12-03\n"
    )
    assert read_history_csv(payload, "Date", "Value", date(2026, 12, 3)) == [
        (date(2026, 12, 1), 1), (date(2026, 12, 2), 3),
    ]


def test_official_rows_leave_duplicate_dates_for_the_provider_to_resolve():
    payload = (
        "Date,Type,Value\n12/02/2026,A,4.5\n12/02/2026,B,\n"
        "12/01/2026,A,0\nbad,A,3\n12/03/2026,B,2\n"
    )
    rows = official_rows(payload, "Date", {"Type", "Value"}, date(2026, 12, 2))
    assert [(day, row["Type"], parse_reading(row["Value"])) for day, row in rows] == [
        (date(2026, 12, 2), "A", 4.5), (date(2026, 12, 2), "B", None), (date(2026, 12, 1), "A", 0),
    ]


@pytest.mark.parametrize("header", ["", "Other,Value", "Date,Other"])
def test_missing_required_columns_fail_before_parsing_dates(header):
    today = date(2026, 12, 2)
    with pytest.raises(ValueError):
        read_history_csv(header, "Date", "Value", today)
    with pytest.raises(ValueError):
        list(official_rows(header, "Date", {"Value"}, today))
