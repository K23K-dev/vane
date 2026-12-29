"""Offline examples for regular, fixed-rate nominal Treasuries, per $100 face.

Run with python check_bonds.py -v. Annual coupon and yield inputs are decimals.
"""

from datetime import date
from math import fsum
import unittest


def dirty_price(rate, coupon, periods, elapsed):
    """Discount semiannual coupons plus principal at a nominal annual yield."""
    return fsum(
        (50 * coupon + (100 if k == periods else 0)) / (1 + rate / 2) ** (k - elapsed)
        for k in range(1, periods + 1)
    )


def solve_yield(dirty, coupon, periods, elapsed):
    """Bisect only within a bracket suitable for these two fixtures."""
    low, high = -0.05, 0.25
    terms = coupon, periods, elapsed
    if not dirty_price(high, *terms) <= dirty <= dirty_price(low, *terms):
        raise ValueError("Target price outside fixture bracket")
    for _ in range(64):
        mid = (low + high) / 2
        if dirty_price(mid, *terms) > dirty:
            low = mid
        else:
            high = mid
    return (low + high) / 2


class TreasuryExamples(unittest.TestCase):
    def test_auction_912810UK2(self):
        # Auction 2025-05-08, issued 2025-05-15, matures 2055-05-15.
        terms = 0.0475, 60, 0
        price = dirty_price(0.04819, *terms)
        self.assertAlmostEqual(price, 98.911312, places=6)
        self.assertAlmostEqual(solve_yield(98.911312, *terms), 0.04819, delta=1e-9)

    def test_buyback_912810TK4(self):
        # Buyback 2026-12-22, matures 2042-08-15. Regular coupon schedule.
        prev, settle, nxt = date(2026, 8, 15), date(2026, 12, 23), date(2027, 2, 15)
        elapsed = (settle - prev) / (nxt - prev)
        self.assertEqual(elapsed, 130 / 184)
        terms = 0.03375, 32, elapsed
        dirty = 79.195 + 50 * terms[0] * elapsed
        self.assertAlmostEqual(dirty, 80.387255, places=6)
        y = solve_yield(dirty, *terms)
        self.assertAlmostEqual(100 * y, 5.3549, places=4)
        self.assertAlmostEqual(dirty_price(y, *terms), dirty, delta=1e-6)
        down, up = (dirty_price(y + bump, *terms) for bump in (-0.0001, 0.0001))
        self.assertGreater(down, dirty)
        self.assertLess(up, dirty)
        dv01 = (down - up) / 2
        self.assertGreater(dv01, 0)
        self.assertAlmostEqual(dv01, 0.090869, places=6)

    def test_par_and_invalid_price(self):
        self.assertAlmostEqual(dirty_price(0.04, 0.04, 20, 0), 100.0)
        with self.assertRaises(ValueError):
            solve_yield(0, 0.04, 20, 0)


if __name__ == "__main__":
    unittest.main()
