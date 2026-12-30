# U.S. ETF directory reference fields

Open **ETF Screener**, then **Market → US ETFs**. Search for `SPY`, `SQQQ` or `HEFA` to check a reviewed listing. The API retains unquoted listings. The screener requires a positive regular-session price, and a detailed profile is optional. A blank mandate field means Vane lacks reviewed data for that listing.

The [directory adapter](../../backend/screener/listings.py) selects ETF-flagged listings across U.S. venues and removes test issues and explicitly identified notes. This scope includes some exchange-traded products such as physical metal trusts. The [market snapshot](../../backend/screener/market.py) combines the directory with [bulk quotes](../../backend/screener/market_quotes.py) and [offline reference data](../../backend/screener/etf_directory.py). See [ETF profiles and distributions](funds.md) for the separate profile and issuer calculations.

## Lookup and evidence

`etf_reference(symbol, exchange, price, as_of)` expects a validated U.S. directory row and the market session date. A supplied price must come from the venue-matched USD quote adapter. The function returns a fresh dictionary of available metrics. The `KEYS` frozenset lists the possible field IDs. The lookup makes no network requests. All records for the same screen use the same session, even when quotes are missing.

The table describes API fields. The screener keeps Exchange (E007). The [filter review](filter-review.md) explains why CFI classification (E004), registration country (E006), the U.S. venue flag (E013), strategy (E014), symbol currency (E015) and USD currency hedge (E098) are absent from filters and columns.

| Fields | Coverage and method |
| --- | --- |
| E007, E013 | Directory exchange and confirmation of a U.S. venue. An exchange listing does not establish worldwide primacy. |
| E015 | USD with a validated positive quote or an exact reviewed U.S. product match. An unquoted, unreviewed listing has no assigned currency. |
| E001–002, E008, E010, E012, E014 | Asset class, brand, focus, tracked index, niche and strategy from the [reviewed mandate table](../../backend/screener/fund_mandates.py). Active products receive no tracking index. |
| E098, E100–103, E105–106 | Explicit currency hedge, index family, daily leverage flag and target, objective, selection and weighting. Preserve zero flags and signed multiples. Omit missing values. |
| E006, E011 | U.S. establishment from the [reviewed registration evidence](offerings.md#e017-ucits-home-state-proxy). Only explicitly named legal registrants in the mandate table receive E011. |
| E016, E017 | Existing [sponsor materials and establishment check](offerings.md#e016-distribution-form). The 2025 form is available from March 1, 2026. The UCITS home-state proxy applies only to reviewed U.S. entities. |
| E004 | The [CFI crosswalk](cfi.md) verifies an exact reviewed ticker, venue, USD and review period. For this check only, use the provider spellings `NYSEArca` and `NasdaqGM`. The four reviewed Nasdaq CFI matches were each in Global Market tier G. E007 keeps the directory venue. |

The venue and security names were checked against [Nasdaq-listed symbols](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) and [other listed symbols](https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt) on December 29, 2026. See the [directory definitions](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs). Verify a symbol's current name and family before adding or updating its venue in `_REVIEWED`. Review product reorganizations, ticker changes, benchmark changes and exchange transfers. A same-venue ticker reuse could evade the runtime guard, which checks the symbol and exchange against this review. These tags describe reviewed products and cannot reconstruct past mandates.

## Verification

With the December 29 directory files stamped 03:01 Eastern and the December 28 close, the offline pass took approximately 2 ms for 5,837 rows without quotes on the development machine. It matched 51 mandates across 38 NYSE Arca, ten Nasdaq, two Cboe BZX and one NYSE listing. These included 40 tracking benchmarks, 15 explicit registrant names, 11 CFI assignments and six signed daily targets. Counts change as listings change.

Run `uv run --locked --extra dev pytest tests/screener/test_etf_directory.py tests/screener/test_funds.py tests/screener/test_cfi.py tests/screener/test_offering.py -q`. The [directory tests](../../tests/screener/test_etf_directory.py) check venue changes, field coverage, invalid dates, quote gaps and independent results with live HTTP disabled.

## Bulk data investigation

The following public data sets were checked on December 29, 2026. They can support a future dated import. The offline lookup does not load them or substitute stale values for quote fields.

- The [SEC fund ticker file](https://www.sec.gov/files/company_tickers_mf.json) returned unique fund identifiers for 4,916 directory tickers in the check. Validate the CIK, series, class and ticker together before using a filing. Some exchange-traded products lack matching fund classes.
- The [SEC prospectus risk/return archive](https://www.sec.gov/data-research/sec-markets-data/mutual-fund-prospectus-riskreturn-summary-data-sets) included a 10.51 MB November 2026 ZIP. Join `sub.tsv` and `scn.tsv` on accession, then match `num.tsv` on accession, series and class. Among the matched listings, 477 had an `ExpensesOverAssets` fact and 89 had a `NetExpensesOverAssets` fact with unit `pure`. These sets overlap. The monthly file covers filings during the period, so complete coverage would need a longer history, amendment handling, effective dates and separate treatment of gross and net costs. Convert reported fractions to percentage points before display.
- The [SEC Form N-PORT archive](https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets) listed a 440.95 MB ZIP for 2026 Q3. Its [file guide](https://www.sec.gov/files/nport_readme.pdf#page=7) identifies `SERIES_ID` and `NET_ASSETS` in `FUND_REPORTED_INFO.tsv`. A reporting series can combine multiple classes. Retain the reporting and filing dates and distinguish series-level net assets from an ETF share class's assets. The investigation checked the archive index and schema only.
