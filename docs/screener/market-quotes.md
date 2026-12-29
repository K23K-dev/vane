# Bulk stock and ETF quotes

`backend/screener/market_quotes.py` uses the existing `YfData` client to query [Yahoo Finance's quote service](https://query2.finance.yahoo.com/v7/finance/quote) for the exact list supplied by the directory. The Nasdaq screener endpoint returned HTTP 403 during the December 29, 2026 check. Yahoo's public quote interface is unofficial and schemas or availability can change. Review provider terms before deploying this outside the local application.

## Contract and limits

Call `get_quotes(cache, now, refresh=False, symbols=names, asset="stock")` with a timezone-aware timestamp. Use `asset="etf"` for ETFs. The response carries `quotes` by normalized ticker, an Eastern session date in `as_of`, retrieval time, stale status and warnings. A cold failure has no quote date. The caller retains the full directory and checks each returned venue before joining. `BULK_KEYS` and `ETF_BULK_KEYS` describe possible metric IDs. Individual rows remain sparse.

- Uppercase tickers use the Yahoo share-class syntax, e.g. `BRK-B`. Distinguish `-A` from preferred `-PA`. Duplicate aliases, duplicate replies and unsolicited symbols are discarded.
- Require the U.S. market, USD quote currency, the expected instrument type and a recognized venue. The ETF listing venues observed were Nasdaq, NYSE, NYSE Arca, Cboe BZX and TXSE. Some directory products have another Yahoo quote type and remain unpriced.
- Bound requests to 900 tickers or 6,400 encoded symbol characters, whichever comes first. Two workers share ten seconds, with at most four seconds per provider call. The ordinary directory requires about seven requests per asset. Yfinance can additionally negotiate a session or retry requests.
- Cache separately by asset and sorted ticker set. Reuse a matching close, retry warnings after five minutes and allow manual refresh. A failed refresh can serve up to seven days of saved quotes with the original date and an explicit stale warning. No rows from another session are merged into a fresh response.
- Only forward a logo from `companyLogoUrl` or `logoUrl` at `https://s.yimg.com/lb/brands/` with an ASCII alphanumeric, underscore or hyphen basename and a lowercase `.png` extension. Reject unexpected hosts, path components, parameters and fragments. The backend does not download images.

## Session data

Use Yahoo `regularMarketTime` in Eastern time against Vane’s `latest_close_check`. Exclude stale symbols and extended-hours quotes from the regular price. If the feed rolls into today's session before its close settles, prefer the matching completed cached bar. On a cold load, use the provider's `regularMarketPreviousClose` with a warning. That field has no separate timestamp, so it can lag on an illiquid security. Omit the partial session's changes, range, volume and relative volume. Market cap scales to the selected close when needed.

The directory API retains rows without quotes. Only a positive regular-session price qualifies a stock or ETF for the screener. For those rows, [session_metrics](../../backend/screener/sessions.py) separately uses the last completed five-minute bar in each extended session for pre-market (S064) and after-hours (S054) prices. Changes use the prior and same-day regular closes respectively. The picker keeps those prices and changes for both assets and omits extended-hours volumes (S055, S065 and ETF aliases E048, E058).

| Columns | Basis |
| --- | --- |
| S038, S041, S042 | Regular price, change in percentage points and change in dollars versus the previous close |
| S028–031, S033, S036 | Percentage and dollar change from open, opening gap, high, low and open |
| S040, S046 | Price × reported volume, and regular share volume |
| S043, S045 | Volume / preceding ten-session average, and 100 × true range / low |
| S001, S005–008, S010, S017, S018, S020, S021, S024, S025 | Analyst average, listing details, float, industry, sector, past and next earnings dates, currency, equity type and shares. Earnings dates may be estimates. |
| S108, S152, S162, S164, S168 | USD trailing EPS, earnings yield, quoted capitalization, price / positive book value and price / positive trailing EPS |
| S256, S257, S259 | Trailing cash dividend / positive EPS, trailing cash dividend per share, and dividend / price. Ratios are percentages. |
| E007, E013, E015 | Venue, verified U.S. listing (API only) and quote currency |
| E107, E109, E113 | Yahoo total assets with net assets fallback, annual net expense ratio already expressed in percentage points, and reported NAV |

Yahoo volume can differ from a later chart revision. On December 28, 2026 the 10-day volume average and 50/200-day price averages for AAPL, JPM, GOOGL and TSLA matched daily histories through the **preceding** session. Keep them under `previous` as S026 and S097.50 / S097.200, with the prior close S038. Require sufficient listing age. A later detailed chart scan computes current-period averages.

Use USD financial currency for earnings, book value and dividends. Suppress common-stock fundamentals on preferred and temporary ticker suffixes. Avoid book and float ratios for hyphenated or visibly multi-class issues. A fund’s total assets can include more than one class. The undated NAV cannot support a contemporaneous premium or discount. Leave categories and distribution yields to more complete sources.

## Verification

Run `python -m pytest tests/screener/test_market_quotes.py -q`. The December 29, 2026 live check made seven requests per asset and matched regular prices dated December 28 for 5,897 of 6,056 stock entries and 5,295 of 5,837 ETFs. All matched venues agreed. The ETF response included 5,203 asset values, 5,243 expenses and 5,246 NAVs. SPY, IBIT, VTI and QQQ each had all three fields. Warm-cache reads matched the live snapshots. Coverage changes by day and should be measured after the final listing join.
