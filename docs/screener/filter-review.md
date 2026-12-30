# Vane screener review

## Current behavior

The stock picker has **198 filters** and the ETF picker has **96**. The latest review removed 34 stock filters, including Vane's holder count date (S920), and 19 ETF filters. Bond filters are unchanged.

The pickers cover 349 of the 491 audited entries. The original audit mapped 473 methods and left 18 unresolved. The table counts the 124 retired audit entries, counting shared filters once for each asset class. Vane-specific fields such as S920 fall outside that count.

| Removed from the screener | Audit IDs | Count | Reason |
| --- | --- | ---: | --- |
| Modeled financial forecasts | S106, S107, S112, S113, S115, S117, S123, S125, S128, S130, S132, S134, S136, S139, S145, S149, S155, S157, S165, S189 | 20 | Vane assumptions drove the projections. Reported financials and analyst estimates remain. |
| Stock and ETF symbol currency, stock instrument type | S020–021, E015 | 3 | All eligible listings quote in USD. Every stock row reports Equity, including preferred shares. |
| CFI classification, registration country and single-venue flag | S002, S004, S016, E004, E006 | 5 | The reviewed CFI list covers 8 stocks and 11 ETFs. Registration covers only 44 stocks and 51 ETFs. All 44 single-venue checks agree. Treasury CFI stays available. |
| Stock IPO deal amount, date, offer price and performance | S011–013, S015 | 4 | The reviewed records cover 13 deal sizes, 17 dates and prices, and 15 split-adjusted returns. |
| Holders of record | S014 | 1 | Only 40 issuers had reviewed counts. A single nominee can represent many shareholders. |
| Absolute changes from open, prior close and prior volume, last regular print and dollar average daily range | S029, S032, S042, S048, S067, E021, E025, E035, E041, E060 | 10 | Percentage changes and ranges are easier to compare across listings. The daily screen uses completed sessions. |
| Awesome oscillator, bull bear power, dollar momentum, moving averages and oscillators ratings, ultimate oscillator and Williams %R | S072, S074, S084, S087–088, S101, S104, E065, E067, E077, E080–081, E094, E097 | 14 | Keep rate of change, RSI, MACD, Stochastic and the combined Technical rating. The rating still uses its underlying calculations. |
| Camarilla, DeMark, Fibonacci and Woodie pivot points | S090, S092–094, E083, E085–087 | 8 | Keep Classic pivots and their support and resistance levels. |
| Per-employee EBITDA, free cash flow, operating income, R&D, assets and debt | S204, S211, S223, S228, S247–248 | 6 | Keep revenue and net income per employee for productivity comparisons. |
| Approximate Tobin's Q and Zmijewski score | S246, S253 | 2 | Keep the individual valuation, profitability and balance sheet ratios. |
| ETF U.S. listing flag | E013 | 1 | The U.S. directory fixed the answer. Exchange still identifies the venue. |
| ETF strategy | E014 | 1 | Only 51 funds had a reviewed strategy. |
| ETF USD currency hedge | E098 | 1 | Only two funds had a verified flag. |
| Pre-market and post-market fields | S049–065, E042–058 | 34 | The stock and ETF screens now use regular-session data only. This removes all pre-market and post-market prices, changes, gaps, ranges and volumes. |
| Bond ratings | B043–044, B047–055 | 11 | Grades described parents and covered only 90 LQD holdings. The app also retires Vane metadata B934 and B935 and skips the live rating lookup. |
| Bond guarantees | B059, B089–090 | 3 | Four LQD positions had documented guarantees. Keep the separate LQD Call terms and prospectus links. |

The picker and table columns share the same selection in `catalog.ts`. The original audit documents retired entries. Extended-hours fields are absent from the generated catalog and are stripped when older cached details are read. Ratings and Guarantees no longer appear as bond views.

## Stock and ETF comparisons

The review covered 255 stock and 153 ETF fields, counting each period and indicator line separately. Numeric filters accept a fixed value. **Compare with** appears when [the comparison rules](../../web/src/features/screener/comparisons.ts) also allow a related field in the active screener. A new field starts with no field comparisons until it has a defined pairing.

| Selected field | Available comparisons |
| --- | --- |
| Beta 252D | Beta 63D and 126D |
| Price | Price levels such as moving averages and pivots, stock valuation levels or ETF NAV |
| MACD line | MACD signal. The histogram already measures the difference and takes a fixed value. |
| Trailing P/E | Forward P/E |
| ETF stock weight | Bond and cash weights. Cumulative top holdings weights each take a fixed value. |
| ETF expenses | Fixed value only |

**Equals** can check whether price touched a session or Donchian extreme. Those ranges include the current session, so a strict breakout is impossible. **Crossed above** and **Crossed below** require daily history for both fields. Changing the condition, period or line clears an incompatible selection.

## Price eligibility

The exchange feeds contained 6,056 stocks and 5,837 ETFs at the check. Of these, 5,897 stocks and 5,295 ETFs had a positive regular-session price. The app validates the full directory before admitting rows to the screener. Search, counts, sorting, filters and detail requests all use the eligible rows. A later successful refresh can readmit a listing. Quote availability alone cannot establish liquidity. If a refresh returns no prices at all, Vane reports a feed error and preserves any previous snapshot. Bonds use their own pricing rules.

## Missing values and partial results

Search for **AAPL** and apply **VWAP · 5 min bars ≥ $1**. Previously, a matching Apple row also showed 6,055 missing values because the count included every unrelated listing. The corrected count uses the search and applicable conditions, skips display-only columns and counts a row once. A known failed condition excludes a row even when another value is unknown. Vane suppresses the count during a scan and while results are partial.

In the original checks, searching for GRNQ in stocks and AAAB in ETFs returned zero matches while their regular quotes were unavailable. The LQD view showed 3,214 holdings, retained Call terms and returned no filters for “rating”. These are snapshot checks. Prices and listing counts will change.

An on-demand filter or sort retries omitted symbols or failed sources needed by the filter or sort once. Completed rows stay cached. A profile failure alone does not invalidate a completed intraday check. A failed intraday request cannot establish that a stock had no regular-session VWAP. Interrupted or stale index details stay separate from confirmed missing values.

Vane checks the eligible directory automatically for filters and sorts. The **loaded** count covers matches checked so far. The progress line shows how many listings have been checked. Scrolling controls which matches are displayed. A display-only column can still retrieve its values as rows come into view.

Regression coverage lives in `web/src/test/ScreenerDirectory.test.tsx`, `screenerRules.test.ts`, `Screener.test.tsx` and `expandedScreener.test.ts`. Run `npm --prefix web test -- --maxWorkers=4 --testTimeout=20000` from the Vane repository.
