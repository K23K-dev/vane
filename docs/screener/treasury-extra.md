# Treasury survey prices and additional contract filters

The local Treasury screener includes dated dealer survey references for eligible fixed nominal notes and bonds. **Check Survey date before comparing rows.** A survey observation has no firm venue, executable quantity, or guarantee of a fill. The displayed ask is inferred. The [existing buyback view](treasuries.md) continues to use historical accepted awards, and the shared equity price stays empty.

## Sources and access

- [TreasuryDirect FedInvest historical prices](https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate) supplies a public date form. The [adapter](../../backend/screener/bond_prices.py) uses an isolated temporary HTTP session to submit the form's default date. It checks the returned heading, column order, and publication window. No form values, cookies, or response documents are persisted. [Today's prices](https://www.treasurydirect.gov/GA-FI/FedInvest/todaySecurityPriceDetail) may be unavailable before the afternoon.
- [Treasury Financial Manual 2-4300, Appendix 1, page 2](https://tfx.treasury.gov/system/files/2024-05/Appendix-1-2-4300.pdf#page=2) explains the reference prices for fixed-principal market-based specials. The New York Fed surveys dealers around 11:15–11:45 a.m. Eastern. FedInvest uses the average of the prevailing bid and offer for purchases and the prevailing bid for redemptions. The public table's BUY therefore represents the midpoint, and SELL represents the bid for the underlying marketable issue. END OF DAY is unused.
- [Treasury's Uniform Offering Circular, Appendix B, II.D](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/31-cfr-part-356.pdf#page=31) provides the regular-period accrued interest and price conversion formulas. Vane uses them to calculate same-day survey yield scenarios. Treasury does not publish those modeled yields in this price table.
- [TreasuryDirect terms of use](https://www.treasurydirect.gov/legal-information/terms/) limit downloads to personal, noncommercial use. Keep these local results out of hosted datasets and public redistributions. The [WSJ Treasury page](https://www.wsj.com/market-data/bonds/treasuries) supplied no verified reusable CUSIP-level feed for this implementation.

## Field map

The [additional registry](../../backend/screener/bonds.py) is `EXTRA_FIELDS`. The original TradingView audit remains a record of the stricter requirements. These automated alternatives have their own labels.

| IDs | Method |
| --- | --- |
| B913 | Date printed in the FedInvest report. Reject future dates, dates outside a seven-day lookback, and regular New York Fed closure days. |
| B003, B005 | Survey bid from SELL. Expressed as percentage of par and USD per $100 nominal principal, respectively. |
| B001, B002 | Implied survey offer = 2 × BUY − SELL, in the same two units. Only present with a valid midpoint. |
| B004 | Implied spread in percentage points = 100 × (implied offer − bid) / BUY. A reported zero can reflect rounding. |
| B029, B030 | Modeled nominal annual yields at the implied offer and observed bid, respectively. |
| B033, B034 | Worst yields equal the corresponding maturity yields on these regular noncallable Treasury issues. |
| B010 | Earliest observed auction date with a positive `price_per100` and a settled, accepted event. This measures auction coverage only. No listing history is assumed. |
| B086, B093 | An explicit `callable = No` on the latest accepted event and no contradictory affirmative call right permit `No call` and a negative make-whole flag. An empty or generic affirmative call field proves neither the frequency nor a make-whole clause. See [31 CFR Part 356, payment terms](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/31-cfr-part-356.pdf#page=17) and the [auction data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/). |

## Precision and missing data

1. Require a unique CUSIP, matching type, coupon and maturity, regular semiannual interest, an original issue date on or before the survey, and an explicit noncallable contract. Exclude bills, TIPS and FRNs because they use distinct price or principal conventions.
2. A zero BUY can appear when only SELL is published. Keep the bid and its yield alone. Reject crossed sides, nonfinite numbers and inconsistent rows. Suppress observations where the nominal zero-yield transaction floor may bind. The displayed precision of the midpoint and bid limits the precision of every derived value.
3. For coupon payment `c` per $100 and remaining fraction `f` of the current period on the survey date, accrued interest is `c × (1 − f)`. Start the maturity value at `100 + c`. Move each full period backward using `c + value / (1 + y / 2)`, then discount the remaining fraction by dividing by `1 + f × y / 2`. Solve for the annual decimal yield `y` at the target clean price plus accrued interest and return `100 × y`. Missing yield solutions leave valid price fields usable.
4. The [feed batch](../../backend/screener/bond_feeds.py) runs the optional report alongside the existing sources. An outage leaves independent auction and contract fields available with a warning. The `screener-treasuries-v2` cache bypasses older snapshots and retains the previous same-day complete result on partial refresh. The existing six-hour cache, five-minute partial retry, and seven-day stale fallback still apply.

B012 still needs explicit international distribution terms. The foreign and international monetary authority award share describes demand from one bidder class. B087 still needs explicit conversion terms. A published TIPS conversion factor is an inflation adjustment. The uncapped-looking FRN rate formula, issuer identity, and dated maturity also supply no evidence for missing cap, covenant, collateral, seniority, put, sinking fund, certification, or sustainability fields. No schedules or flags are generated from an omitted term.

## Verification

Run `.venv\Scripts\python.exe -m pytest tests/screener/test_bonds.py tests/screener/test_treasury_extra.py -q`. [Regression tests](../../tests/screener/test_treasury_extra.py) include the official Treasury example of a 99.730918 price yielding 9.54%, a one-sided survey, mismatched terms, schema changes, missing sources and cache reuse.

In a live check on December 29, 2026, the December 28 report matched 354 of 465 issues. Of those, 328 had a usable midpoint. The first priced auction was available on 461 issues and 415 had explicit noncallable terms. For CUSIP `912810TK4`, a midpoint of 79.140625 and bid of 79.093750 gave an implied offer of 79.187500, a 0.11846% spread and modeled bid and offer yields of 5.36676% and 5.35643%. Coverage changes with the report and the outstanding universe.
