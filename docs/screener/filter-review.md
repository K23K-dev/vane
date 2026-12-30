# Vane screener review

## Current behavior

The filter and column pickers now offer 401 of the 491 audited entries. The original register still documents the 473 mapped methods and 18 unresolved gaps. The table below accounts for the 72 retired entries. It counts shared stock and ETF filters separately.

| Removed from the screener | Audit IDs | Count | Reason |
| --- | --- | ---: | --- |
| Modeled financial forecasts | S106, S107, S112, S113, S115, S117, S123, S125, S128, S130, S132, S134, S136, S139, S145, S149, S155, S157, S165, S189 | 20 | Vane assumptions drove the projections. Reported financials and analyst estimates remain. |
| Stock IPO date | S012 | 1 | Only 17 listings had reviewed dates. The IPO offer price remains. |
| ETF U.S. listing flag | E013 | 1 | The U.S. directory fixed the answer. Exchange still identifies the venue. |
| ETF strategy | E014 | 1 | Only 51 funds had a reviewed strategy. |
| ETF USD currency hedge | E098 | 1 | Only two funds had a verified flag. |
| Pre-market and post-market fields | S049–065, E042–058 | 34 | The stock and ETF screens now use regular-session data only. This removes all pre-market and post-market prices, changes, gaps, ranges and volumes. |
| Bond ratings | B043–044, B047–055 | 11 | Grades described parents and covered only 90 LQD holdings. The app also retires Vane metadata B934 and B935 and skips the live rating lookup. |
| Bond guarantees | B059, B089–090 | 3 | Four LQD positions had documented guarantees. Keep the separate LQD Call terms and prospectus links. |

The picker, comparison values and table columns share the same selection in `catalog.ts`. The original audit documents retired entries. Extended-hours fields are absent from the generated catalog and are stripped when older cached details are read. Ratings and Guarantees no longer appear as bond views.

## Price eligibility

The exchange feeds contained 6,056 stocks and 5,837 ETFs at the check. Of these, 5,897 stocks and 5,295 ETFs had a positive regular-session price. The app validates the full directory before admitting rows to the screener. Search, counts, sorting, filters and detail requests all use the eligible rows. A later successful refresh can readmit a listing. Quote availability alone cannot establish liquidity. If a refresh returns no prices at all, Vane reports a feed error and preserves any previous snapshot. Bonds use their own pricing rules.

## Missing values and partial results

Search for **AAPL** and apply **VWAP · 5 min bars ≥ $1**. Previously, a matching Apple row also showed 6,055 missing values because the count included every unrelated listing. The corrected count uses the search and applicable conditions, skips display-only columns and counts a row once. A known failed condition excludes a row even when another value is unknown. Vane suppresses the count during a scan and while results are partial.

In the original checks, searching for GRNQ in stocks and AAAB in ETFs returned zero matches while their regular quotes were unavailable. The LQD view showed 3,214 holdings, retained Call terms and returned no filters for “rating”. These are snapshot checks. Prices and listing counts will change.

An on-demand filter or sort retries omitted symbols or failed sources needed by the filter or sort once. Completed rows stay cached. A profile failure alone does not invalidate a completed intraday check. A failed intraday request cannot establish that a stock had no regular-session VWAP. Interrupted or stale index details stay separate from confirmed missing values.

Vane now reads saved histories and details from SQLite on demand. The header says **loaded** if results are still partial. Scroll to load more or choose **Table → Check all listings** for a full comparison. The extra line with the directory size, exchange names and running counter is gone.

Regression coverage lives in `web/src/test/ScreenerDirectory.test.tsx`, `screenerRules.test.ts`, `Screener.test.tsx` and `expandedScreener.test.ts`. Run `npm --prefix web test -- --maxWorkers=4 --testTimeout=20000` from the Vane repository.
