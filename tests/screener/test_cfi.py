"""Reviewed classifications must stay bound to one security."""
import re

import pytest

from backend.screener import cfi

DAY = "2026-12-28"


def test_dated_crosswalk_has_unique_valid_isins_and_complete_classifications():
    pairs = [(isin, code) for isin, _, code in (*cfi.STOCK.values(), *cfi.ETF.values())]
    pairs.extend((isin, row[-1]) for isin, row in cfi.TREASURIES.items())
    assert len(set(i for i, _ in pairs)) == len(pairs)
    for isin, code in pairs:
        assert re.fullmatch(r"US[A-Z0-9]{9}[0-9]", isin) and re.fullmatch("[A-Z]{6}", code)
        digits = "".join(str(int(char, 36)) for char in isin)
        assert sum(sum(divmod(int(n) * (1 + i % 2), 10)) for i, n in enumerate(reversed(digits))) % 10 == 0


def test_share_class_and_venue_are_exact():
    info = {"S005": "NASDAQ", "S020": "USD", "S021": "Equity"}
    assert cfi.cfi_values("stock", "GOOGL", info, DAY) == {"S002": "ESVUFR"}
    assert not cfi.cfi_values("stock", "GOOG", info, DAY)
    for key in info:
        assert not cfi.cfi_values("stock", "AAPL", {**info, key: None}, DAY)


def test_funds_tracking_the_same_index_can_have_different_codes():
    info = {"E007": "NYSEArca", "E015": "USD"}
    for ticker, expected in [("IVV", "CEOJLS"), ("SPY", "CEOGEU"), ("VOO", "CEOJMS")]:
        assert cfi.cfi_values("etf", ticker, info, DAY) == {"E004": expected}
    assert not cfi.cfi_values("etf", "QQQ", info, DAY)
    assert not cfi.cfi_values("stock", "IVV", info, DAY)


@pytest.mark.parametrize("day", ["", "2026-12-27", "2027-04-01", "2027-02-29", None])
def test_reject_unreviewed_dates(day):
    assert not cfi.cfi_values("etf", "SPY", {"E007": "NYSEArca", "E015": "USD"}, day)


def test_treasury_identity_requires_cusip_and_terms():
    info = {"B009": "Bond", "B013": "USD", "B015": "2054-02-15", "B082": 4.25}
    assert cfi.cfi_values("bond", "912810TX6", info, DAY) == {"B007": "DBFTFR"}
    assert not cfi.cfi_values("bond", "912810QB7", info, DAY)
    for key in info:
        assert not cfi.cfi_values("bond", "912810TX6", {**info, key: None}, DAY)
