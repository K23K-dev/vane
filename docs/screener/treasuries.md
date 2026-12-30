# Individual U.S. Treasuries in the local screener

The [hosted screener](../operations.md#refresh-the-hosted-bond-screener) uses Treasury Fiscal Data and Federal Reserve reference rates. The survey and supplementary TreasuryDirect feed described below are local features.

The **Treasuries** list in **Bond Screener** shows settled, unmatured marketable U.S. Treasury issues, one row per CUSIP. Auction results, dealer surveys and historical buybacks cover different dates. The screen has no executable quotes.

## Verify the feature

Start the [local dashboard](../../README.md#run-locally) and open [Screener](http://127.0.0.1:8765/?view=screener). Open the asset selector, choose **Bonds** and keep **Treasuries** in the list dropdown. Search by CUSIP or Treasury type. Sort by maturity in ascending order to put the shortest remaining terms first.

- **Terms** shows type, maturity, coupon, outstanding amount, balance date and original issue date. Try a range of maturity dates in combination with the coupon filter.
- **Auctions** shows the most recent settled auction and the original offering separately. A bond reopened at a new price keeps the same original issue date, term and maturity.
- **Survey** shows the observation date, indicative bid, implied ask, spread and modeled yields for eligible nominal notes and bonds. The [FedInvest guide](treasury-extra.md) explains why an issue can show a bid without an ask.
- **Buybacks** and **Risk** show dated historical Treasury purchases. Check the buyback date before comparing yields or risk across securities. A price or yield filter drops issues without an eligible observation. A column-only selection keeps them visible.

Use `GET /api/screener?asset=bond` for the snapshot. Add `&refresh=true` to bypass the cache. Search and sort the result locally. The endpoint takes no user credentials. The market-wide stocks and ETF ticker parameter is disabled for Treasury requests.

## Scope and field IDs

The [Treasury registry](../../backend/screener/bonds.py) separates the original terms and historical buybacks in `FIELDS` from the [additional Treasury filters](treasury-extra.md) in `EXTRA_FIELDS`. Compare the labels and calculation basis with the [original bond audit](bonds.md) before using a substitute field.

| Field IDs | Meaning |
| --- | --- |
| B001–005, B029–030, B033–034, B913 | Dated survey bid, implied offer and spread, modeled yields to maturity and worst, and survey date |
| B007 | [Reviewed CFI classification](cfi.md) on exact matches within the review window |
| B010, B086, B093 | First priced auction and documented call restrictions |
| B006, B009, B011, B013–016, B018, B022–025, B061–063, B097, B104 | Contract structure, identity, residual term, maturity, original offer, redemption and issuer |
| B066–070, B091–092 | Original principal, denominations, dated outstanding principal and indexation |
| B072–083, B085 | Coupon terms and current rate where supported, including FRN lockouts and announced resets |
| B019–021 | Most recent accepted nominal buyback price per $100 face, price as a percent of par and price basis |
| B008, B028, B032, B035–041, B071 | Historical coupon yield, maturity and worst yields, yield sensitivity, fitted spreads and accrued interest |
| B017, B026, B064, B065 | Substitutes for ownership form, volume, sector and face value. These give electronic holding form, buyback par accepted, Vane's sovereign sector and a $100 calculation basis. |
| B900–904 | Monthly balance date, original issue date, latest settled auction date, price per $100 and nominal auction yield or bill investment rate |
| B905–909 | Buyback date, settlement date, years remaining, FRN spread and next unadjusted coupon date |
| B910–912 | FRN index observation date, dirty buyback price and TIPS auction real yield |

For field-level formulas and missing dependencies see [the implementation register](implementation.csv). Issue attributes such as country or issuer may be constant within this universe. Open the **Treasuries** dropdown and choose **LQD holdings** or **HYG holdings** for [corporate fund positions](corporates.md), [parent credit disclosures](credit.md) and [selected issue terms](indentures.md).

## Source pipeline

[The feed adapter](../../backend/screener/bond_feeds.py) uses public data without a key. It requests the following sources concurrently, with up to five workers and a 12-second batch budget.

| Data | Selection and checks |
| --- | --- |
| [Treasury Fiscal Data auctions](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/) | Retrieve the history of auctions with issue date on or before today and maturity after today. Check total page and row counts. |
| [TreasuryDirect security search](https://www.treasurydirect.gov/TA_WS/securities/search?format=json&startDate=2026-09-01&endDate=2026-12-29) | Supplement delayed Fiscal Data auction results with a 150-day lookback and announced auctions up to 14 days ahead. Normalize field names and dates. Future events can affect scheduled resets. They never enter the settled issue list. |
| [FedInvest historical prices](https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate) | Validate the report's date and headings, then match nominal notes and bonds by CUSIP, maturity, type and coupon. See [survey calculations and usage limits](treasury-extra.md). |
| [Monthly statement of the public debt](https://fiscaldata.treasury.gov/datasets/monthly-statement-public-debt/) | Read 70 days of marketable debt reports from `mspd_table_3_market`. Select the latest report on or before the snapshot date. Join by CUSIP and maturity and require a single unambiguous balance. Convert millions of USD to dollars. |
| [Treasury buyback operations and security details](https://fiscaldata.treasury.gov/datasets/treasury-securities-buybacks/) | Use the trailing 365 days. Join by operation date and Eastern start time, require published results and settlement by today, reconcile accepted security count and par totals, then join the latest accepted nominal operation by CUSIP, maturity and coupon. |
| [Federal Reserve nominal fitted curve](https://www.federalreserve.gov/data/nominal-yield-curve.htm) | Read the [CSV](https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv) header and trailing data using HTTP ranges. Verify matching entity tags across responses. Use the row for the operation date only. The Fed's research estimates may arrive later and be revised. |

The date in `as_of` is the Eastern calendar date of the universe check. Each row's `symbol` is its CUSIP, `sector` is its Treasury type, and `metrics` contains only supported observations. The shared equity fields `price`, `pe` and `eps_growth` stay null. The arrays `history` and `dates` stay empty. No auction or buyback print enters the equity price field.

The [snapshot assembler](../../backend/screener/bonds.py) keys auction observations by CUSIP, auction day and issue day. TreasuryDirect takes precedence on overlapping settled events. A valid issue needs a positive accepted amount. Reject conflicts in contract terms, coupons or original issue dates. Remove known calls, unissued announcements and matured securities. Preserve the first non-reopening event for original fields and the latest settled event for auction fields. The snapshot is a summary, so individual reopening records remain at the source.

Snapshots are cached in `screener-treasuries-v2` for six hours on the same Eastern date. Partial snapshots retry after five minutes. A failed refresh may fall back to a dated snapshot up to seven days old with `stale=true`. A same-day complete snapshot survives an incomplete refresh. Secondary failures leave usable terms visible with warnings. With no usable auction history or cache, the route returns HTTP 502. An issue without an accepted buyback retains its other fields.

## Numerical conventions

[Coupon and pricing code](../../backend/screener/bond_math.py) uses unrounded values internally. Percentages are in percentage points, face amounts in actual USD and quoted prices per $100. Buyback curve spreads use basis points. The implied survey spread uses percent of the midpoint. The [Treasury pricing guide](https://www.treasurydirect.gov/marketable-securities/understanding-pricing/) explains the instrument types.

- Residual term buckets use three- and ten-year calendar anniversaries. Years left uses actual days divided by 365.25. Coupon dates are anchored to the maturity day or calendar month end, so February does not shift later payments. They are contractual dates before any holiday payment delays.
- Divide the monthly nominal balance by original accepted par for the outstanding ratio. Reopenings can raise it above 100%. Suppress this ratio and nominal offer comparisons for inflation-protected principal. TIPS real yields have a separate column. An FRN margin is distinct from an auction yield.
- For a floating-rate note, take the latest eligible 13-week bill auction high discount rate `d` as a decimal. Convert it to an actual/360 simple money market rate using `d / (1 − d × days / 360)`. Add the fixed spread and apply the zero floor. Reset the following calendar day subject to the preceding two New York Fed business days of lockout before issue or interest dates. The implementation uses the regular [New York Fed holiday calendar](https://www.newyorkfed.org/aboutthefed/holiday_schedule) and announced issue dates. Exceptional closures could change this result. Suppress the coupon for an index older than 12 days. A future reset requires a documented auction date. See the [FRN term sheet](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/frn-term-sheet.pdf) and [31 CFR 356 Appendix B](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/31-cfr-part-356.pdf).
- For regular, noncallable nominal fixed-rate bonds and notes, add accrued interest at settlement to the accepted clean buyback price. Use the elapsed fraction of the coupon period and semiannual compounding. Reprice to within 0.0000001 per $100 after bisection. A failed bracket leaves yield-dependent fields empty. The modeled yield to worst equals yield to maturity for these plain option-free cash flows.
- Compute duration from present-value weighted cash-flow times. Modified duration divides by one plus half the annual nominal yield. Central 1 bp bumps give positive DV01 per $100 face and yield convexity. These are historical settlement analytics.
- Validate the six-parameter Svensson fit against the one- and ten-year published zero rates. Rebase discount factors from the operation date to settlement using the calendar lag in years. Solve [F-spread](https://www.tradingview.com/support/solutions/43000788427-f-spread/) with a continuous shift and [Z-spread](https://www.tradingview.com/support/solutions/43000788426-z-spread/) with an additive annual-effective shift. G-spread uses the linear interpolation of the Fed's coupon-equivalent par yields between one and 30 years. No extrapolation for the G-spread. Missing operation-day curve data leaves the spreads blank. These are model-relative residuals on sovereign bonds.

## Verification record

The December 29, 2026 live run returned 465 unique issues in about 1.85 seconds from a cold local cache. A cached repeat took about 8 ms. The list contained 241 nominal notes, 113 nominal bonds, 53 TIPS, 50 bills and 8 FRNs. Fiscal Data's auction feed alone stopped in October, which motivated the TreasuryDirect supplement.

The November 30 balance report matched 455 records. The trailing year contained accepted nominal buybacks on 180 covered issues. Historical F- and Z-spreads were available for 173 issues and G-spread for 135. The Fed's last fitted curve was December 18, so the December 22 buybacks correctly omitted curve-relative values. B077 was empty because the next 13-week auction was unannounced in the retrieved data. A [separate survey check](treasury-extra.md#verification) records observations and yields from the December 28 report.

CUSIP `912810TK4` was accepted on December 22 at 79.195 per $100, with settlement on December 23. For its 3.375% coupon and August 15, 2042 maturity, Vane returned dirty price 80.387255, historical yield 5.354899% and DV01 of $0.090869 per $100. This independently replays the [original audit example](bonds.md).

Run the [offline regression tests](../../tests/screener/test_bonds.py) from the repository root.

```sh
uv run --locked --extra dev pytest tests/screener/test_bonds.py tests/screener/test_treasury_extra.py tests/screener/test_cfi.py -q
```

For an optional live refresh with Vane running locally, use the following PowerShell commands. The first call contacts the upstream sources.

```powershell
$result = Invoke-RestMethod 'http://127.0.0.1:8765/api/screener?asset=bond&refresh=true'
$result | Select-Object as_of, universe_size, partial, stale, warnings
$result.rows | Group-Object sector | Select-Object Name, Count
$result.rows | Where-Object { $_.symbol -eq '912810TK4' } | Select-Object -ExpandProperty metrics
```
