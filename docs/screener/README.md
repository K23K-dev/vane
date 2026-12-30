# Vane screener feasibility audit

**Implementation update** · See the [current exchange coverage](directory-coverage.csv), [current implementation](implementation.md), [review of the original 82 gaps](follow-up.md), [491-entry register](implementation.csv) and [measured coverage](coverage.csv) for the local stock, ETF and bond screens. This page preserves the original feasibility review. Its classifications are historical estimates.

**December 29, 2026 · U.S. listings · Local personal use · Research only**

Start with one daily price engine for stocks and ETFs. It can cover **58 shared calculations across 116 menu entries** before adding a filing parser. Protect the current adjusted-return, drawdown and Sharpe filters. Add filing-based stock metrics next. Offer Treasury terms in a separate bond universe and keep transaction-based yields in a dated historical view.

## Results

[Filter catalog](filters.csv) · [Source register](sources.csv) · [Verification script](verify.py)

| Menu | Ready | Limited | Proxy | Gap | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Stock](https://www.tradingview.com/screener/) | 148 | 83 | 12 | 18 | 261 |
| [ETF](https://www.tradingview.com/etf-screener/) | 60 | 41 | 16 | 4 | 121 |
| [Bond](https://www.tradingview.com/bond-screener/) | 0 | 53 | 15 | 41 | 109 |
| **All entries** | **208** | **177** | **43** | **63** | **491** |

**How many work with APIs alone?** The selected routes include 203 Ready and 134 Limited entries using zero-cost APIs. Of those 337, 222 are stock entries, 79 are ETFs and 36 are bonds. The remaining 48 direct or limited routes rely on public files, mixed inputs or individual disclosures. We exclude 43 alternatives and 63 unresolved requirements from those figures. Each count refers to a menu entry. Equal names can have different meanings across assets.

- **Ready** means a broadly applicable calculation or lookup is documented for the stated U.S. scope, typically after the close or as filings become available. It still needs implementation, provider checks and coverage tests. A fund with no price history or issuer without a comparable accounting line can have a missing result.
- **Limited** means a specified subset, timeline, extraction step, quota or narrower definition applies. The 53 Limited bond rows include fields that barely vary across Treasuries and historical analytics conditional on a recorded transaction. None provides broad live corporate bond coverage.
- **Proxy** means a different signal could be offered under its own name. Hide it by default if the source or rights are unresolved. Never silently substitute it.
- **Gap** means the audit did not establish a dependable free automated route. The required inputs and computation describe a future contract. A contextual reference in this row does not supply the missing feed.

### Reading the files

In `filters.csv`, `id` is frozen to the first audited inventory. Keep existing IDs stable during updates. `asset`, `category` and `name` match observed English menus. `upgrade_badge` records only the literal lock message beside an option. `status` is the engineering assessment. `route` is a conservative acquisition class, `sources` lists comma-separated keys into `sources.csv`, and the final three columns describe raw inputs, the calculation or lookup, and limitations. A dash indicates that no suitable source was identified. Documented methods, billing pages and schemas can appear alongside actual providers.

The API route allows a free key and local computation. Files / mixed includes machine-readable bulk files and combinations with APIs. Disclosure requires issuer-specific downloads or document extraction. Alternative and Unverified correspond to Proxy and Gap. Routes describe the suggested implementation, so switching providers can change the classification. Optional reference tables or formula definitions do not themselves turn an API into a file-based feed.

In `sources.csv`, **Sample** means at least one usable response was inspected. **Reference** means a specification, policy or other desk research. **Method** supplies calculation guidance. **HTTP 401**, **HTTP 403** and **No usable demo** record incomplete probes. These labels apply to a source, never to every row or symbol using it. No paid subscription, account credentials or TradingView data feed were used.

## What the upgrade labels mean

The Basic session showed 23 stock entries with an explicit upgrade badge. It also showed a subscription prompt for five-minute RSI. A missing badge says nothing about other restrictions, timeframes or plan changes. Here is the subset for which the audit found something useful.

| IDs | Candidate approach | Bounds |
| --- | --- | --- |
| S117 | Use FMP annual net income estimate | Restricted symbols. Retain the vendor label and accounting basis. |
| S161, S169, S175 | Divide enterprise value by forecast revenue, close by forecast EPS, or market cap by forecast revenue | Use the same forecast horizon, price date and currency. Alpha Vantage demos returned IBM estimates. Scale is quota-bound. |
| S112, S113, S125, S155, S157 | Use modeled EBIT, EBITDA and SG&A and the two resulting EV multiples | Five Proxy entries. [FMP methodology](https://site.financialmodelingprep.com/de/insights/platform/fmp-updates-how-forward-ebit-and-ebitda-estimates-are-calculated) and its [estimates FAQ](https://site.financialmodelingprep.com/developer/docs/stable/tipranks-pit-by-analyst) describe modeled inputs. |
| Remaining 14 | Leave disabled | No verified free source for those forecasts, including balance-sheet estimates and forward book value. |

Use [FMP Basic](https://site.financialmodelingprep.com/pricing-plans) only for verified symbols. Its documentation limits annual estimates to 87 symbols. The standard [Alpha Vantage allowance](https://www.alphavantage.co/support/api-key/) is 25 calls per day for most datasets. A one-request-per-symbol endpoint alone would take at least 20 days for 500 symbols. Five-minute RSI can instead use delayed consolidated history for a watchlist. The bar size and delay must both be visible.

## Existing code and proposed work

The checkout had an uncommitted local screener. This audit leaves its source, tests, cache, deployment and credentials unchanged. These are proposed steps.

1. **Capture listing identity.** `scripts/build_ticker_directory.py` reads the ETF flag and currently emits names for search. The checked-in `web/src/lib/listings.tsv` had 11,718 search rows. Preserve type and venue before cleanup, keep the old search format compatible, and create a versioned instrument ID. Do not equate the directory size with supported coverage. See [listings and ETF data](listings-and-funds.md).
2. **Fill a market snapshot asynchronously.** `backend/screener/api.py` checks 44 equities, requires 127 adjusted closes, uses four workers and has a 15-second fetch budget. Two upstream requests per listing would imply up to 23,436 calls for a cold pass through that entire search list. Move refresh out of the request path, batch by provider, cache raw bars by symbol and date, and recompute only affected windows. A timer in `backend/daily_refresh.py` can invoke the same job as a manual local refresh. See [price and volume](market.md).
3. **Reuse shared calculations.** In `web/src/features/screener/screen.ts`, preserve the existing price, P/E, EPS growth, return, risk and watchlist behavior. Introduce typed rules with independent intervals and periods, including categorical membership, thresholds, ranges and crosses. Keep Vane's existing metrics separate where the formulas differ. A result should carry units, observation date, availability date, source, method version and reason for a missing value. Filter the stored snapshot locally. Publish counts of eligible and missing instruments for each rule.
4. **Add financial statements by issuer.** Reuse the filing across metrics. Preserve class-specific prices, reporting periods and revisions. Verify tags against ordinary companies and exceptions such as banks before enabling each family. See [financials and estimates](financials.md).
5. **Separate fund and bond evidence.** Start ETF-specific fields with dated holdings concentration, net assets and eligible class expenses. Add individual Treasury dates, coupons, type and outstanding principal first. Store each auction and buyback as an event. Never combine a stale buyback mark with today's curve. See [individual bonds](bonds.md).

### Suggested acceptance checks

- Start with Vane's 44 symbols, broad and bond ETFs, multiple share classes, one recent IPO and a bank. Report requested, matched, stale, missing and rejected counts by asset and field. An incomplete history for a 200-day mean should leave the 20-day mean usable.
- Store dates and data lineage in a local snapshot. Validate the complete batch before swapping the current pointer. Keep the last valid dated values on outages. Show delayed, historical, partial or stale status explicitly. Do not let a zero, later restatement or silent venue switch fill a gap.
- Compare formulas with independent fixtures for splits, dividends, half-days, missing bars, fiscal changes, fund classes and zero denominators. Verify that UI rule changes make no upstream requests. Test the local router and verify that the [hosted reader](neon.md#hosted-screener) allows anonymous reads and rejects writes.
- Review usage rights before exposing any new source publicly. [Alpaca's redistribution notice](https://alpaca.markets/support/redistribute-alpaca-api) and issuer workbook restrictions matter even when personal access has no subscription cost.

## Audit record and reproducibility

On December 29, 2026 the browser review enumerated Add filter options for all 20 categories. We counted menu entries once per asset, excluding periods, thresholds, saved screens, sort columns and hidden or undiscovered options. There were 398 distinct names, including 86 shared by stocks and ETFs. Exactly 79 stock and ETF entries share one market or technical implementation. The formulas describe Vane's intended interpretation. Vendor-specific classifications and exact numerical parity require separate checks.

- [Nasdaq listed file](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) and [other listed file](https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt) yielded 5,580 and 7,719 rows before screening, excluding footer records. Excluding test issues left 1,303 and 4,583 ETF flags respectively. The flags still need classification checks.
- Public samples covered IBM daily prices, statements, earnings and estimates, the IVV issuer workbook, and Treasury auctions, outstanding amounts and buybacks. The detail pages record dates, cross-checks and failure cases. The SEC returned HTTP 403 to direct requests, Alpaca required authentication, and FMP entitlements were reviewed from documentation. Verify a declared contact and [SEC fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) before new EDGAR tests. The ETF profile and earnings calendar demos did not yield usable sample records.
- The scripts below use Python 3.11+ and the standard library. They do not contact providers. From a standalone extraction run `python verify.py`, `python check_bonds.py -v` and `python check_prices.py`. From the repository root run the commands below. The archive argument uses Vane's bundled historical closes.

```sh
python docs/screener/verify.py
python docs/screener/check_prices.py --archive web/public/data/history
python docs/screener/check_bonds.py -v
```

Optional inputs are described in the detail pages. For annual IBM statements, save the three [demo responses](https://www.alphavantage.co/documentation/) and pass their file paths in order to `python check_financials.py income.json balance.json cashflow.json` from this directory. Data vendors can revise history. The replay flags differing net income values in the original sample.

### Updating the audit

Keep the CSV pair as the editable record. Revisit source terms, quotas and effective dates before changing status. Record the endpoint, sample, exception and date here. For new menu snapshots, compare the ordered labels in each group with `verify.py`. The verifier rebuilds the visible suffix ` Upgrade to access` and joins the option strings with a pipe before checking each 32-bit rolling checksum. Reconcile changes against the UI before replacing fixtures. Recount the summary, regenerate any distributed copies, and rerun the checks. The checks catch inventory drift and broken references. They do not certify every provider value or TradingView parity.
