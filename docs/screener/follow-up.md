# What changed for the 82 import-only filters

**Reviewed December 29, 2026** · [82-row measurement](follow-up.csv) · [All 491 entries](coverage.csv) · [Developer guide](implementation.md)

The [current picker](implementation.md) covers **431 of 491 audited entries** across stocks (237), ETFs (115) and bonds (79). The original audit mapped 473 entries without user files. The [filter review](filter-review.md) removed 42 of those entries from the picker and columns, including modeled scenarios, stock IPO dates, ETF venue flags, strategy and USD currency hedge, bond ratings and guarantees, and extended-hours volumes. Stocks and ETFs retain pre-market and after-hours prices and changes from completed five-minute bars.

## Original measurements

The original follow-up mapped **64 of the 82** import-only entries. Every addition returned a value in at least one of the five lists tested. The table and CSV preserve those measurements, including fields removed from the screener.

| Route | Stocks | ETFs | Bonds | Total |
| --- | ---: | ---: | ---: | ---: |
| Fetched from public sources or calculated from them | 2 | 0 | 23 | 25 |
| Automatic match to reviewed records | 7 | 3 | 14 | 24 |
| Vane scenarios | 15 | 0 | 0 | 15 |
| No verified source | 1 | 1 | 16 | 18 |
| **Originally import-only** | **25** | **4** | **53** | **82** |

The route is the primary way to get a result. Some combine methods. For example, a bond’s call schedule can come from Treasury terms or a reviewed corporate prospectus. Each row counts once. The downloaded file has the audit label, Vane label, method or remaining gap, source, guide and coverage for each relevant list. A dash means unknown. Negative flags require evidence.

## What the checks found

| Evidence and refresh | Observations on the test lists | How to read the result |
| --- | --- | --- |
| [Bank statements](estimates.md), fetched | S120 populated on two of the 44 reference stocks | Add Yahoo's signed credit-loss provision to revenue for the matched period. Loss charges reduce the result. |
| [SP Funds holdings](supplement.md), sponsor file fetched by Vane | S019 matched 21 stocks | Presence in SPUS is a portfolio observation. Absence says nothing about Sharia compliance. |
| [Treasury price survey and auctions](treasury-extra.md), fetched | 354 bids, 328 implied offers, 461 first priced auctions and 415 explicit noncallable issues across 465 Treasuries | Offer equals twice the midpoint less the bid. Dated survey estimates cannot be executed. |
| [Parent credit disclosures](credit.md), fetched for reviewed issuers | 90 of 3,214 LQD holdings across three parents. None in the HYG sample. | Each agency grade has a basis and retrieval date. B043 and B044 are Vane summaries of the parent data. |
| [ESMA FIRDS](cfi.md), reviewed | CFI assigned to 8 stocks, 11 ETFs and 5 Treasuries | The lookup closes after March 31, 2027 pending another review. |
| [Issuer and SEC records](offerings.md), reviewed | 17 IPO dates and prices, 13 gross deals, 15 split-adjusted returns and 40 counts of registered holders | IPO price differs from first-day close. The number of beneficial owners is unknown. |
| [Fund reports](offerings.md), reviewed | 14 tax forms for 2025 and 44 negative UCITS home-state checks | Tax classification applies to the stated year only. A home-state check cannot confirm authorization. |
| [Adjusted EPS guidance](supplement.md), reviewed | S170 matched 12 stocks | Close divided by the midpoint of issuer guidance. Check the filing and fiscal dates. Nine ranges expire December 31, 2026. |
| [Final SEC offering documents](indentures.md) and [issuer reports](support.md), reviewed | 57 LQD positions with call terms, 53 with a selected covenant, four with documented guarantees, two with green designations | The terms describe the original issue. A par window can follow an earlier make-whole call right. Open the linked evidence for exceptions. |
| [Scenarios](estimates.md), calculated | 15 new modeled fields populated for 9 to 40 stocks each | Conditional estimates use stated payout, margin, growth or stability assumptions. They do not measure analyst consensus. |

## Why the other 18 stay out of the default picker

| IDs | Evidence still needed |
| --- | --- |
| S003, E005 | Country-level income on a consistent basis. Sales geography, fund domicile and portfolio weights cannot establish that split. |
| B012, B042 | Verified placement geography and a defined rank methodology. Auction bidder fills and seniority measure different things. |
| B045, B046, B056–B058 | Current issue-specific grades and outlooks tied to stable debt identifiers. The [ratings review](bonds.md) discusses delayed history. The public parent pages cannot resolve these. |
| B027, B031, B096, B100, B101, B105 | Applicable call and put schedules, including first legal exercise, notice, prices, dates and a consistent valuation basis. The earliest make-whole exercise cannot be inferred from the issue date. |
| B084, B087, B107 | Contractual rate caps, explicit conversion rights or issue-specific compliance evidence. Unknown options and missing certifications stay blank. |

## Recheck and extend

1. Start with [initial-imports.txt](initial-imports.txt), the fixed baseline. Use [filters.csv](filters.csv) for original meanings. Keep IDs stable across new sources.
2. Enter each supported definition in the relevant backend registry. Name and date any proxy in the UI. Put the primary evidence and review deadline in the linked guide. Test at least one positive join and a mismatched identity or period. For calls, verify the notice window, spread and par transition against the final prospectus.
3. Follow [the reproduction commands](implementation.md#maintaining-the-catalog). The coverage check writes both CSVs without loading user files. Aggregate counts measure fields with at least one observation. A value can be zero. Distinct instruments can appear in both funds.
4. When a verified field gains an automated route, keep the [legacy CSV identifiers](import.md) distinct from the provider fields. Check [isSelectableMetric](../../web/src/features/screener/catalog.ts) separately for picker eligibility.

The two fixed QA samples of 44 symbols each, 465 Treasury issues, 3,214 LQD and 1,326 HYG fund positions form a dated sample. The [full default directories](directory-coverage.csv) are measured separately. Coverage varies with holdings, issuer changes, reporting dates, rate limits and reference-table expiry. Review source permissions before any hosted use.
