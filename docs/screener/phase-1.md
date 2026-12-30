# Phase 1 · Daily stock and ETF filters

> Historical release and formulas. [Current listing coverage](directory-coverage.csv) and [current API behavior](implementation.md#api-and-loading-behavior) supersede the original 44-symbol examples. Both markets now start with the exchange directories. The repeatable indicator test uses explicit sample tickers.

This page records the first release. The [current implementation](implementation.md) adds stock financials, ETF data, extended sessions, bond screens and crossover rules.

**Implemented locally on December 29, 2026.** Both menus expose the same 58 filters. The 21 market and 37 technical filters produce 143 selectable values per symbol once periods and companion lines are included. The first universe has 44 stocks across 11 sectors and 44 U.S.-listed ETFs across eight categories. The [491-entry audit](README.md) records feasibility. This guide tracks the working release.

## Try the screener

1. Follow the [local setup](../../README.md#run-locally), then open [Screener](http://127.0.0.1:8765/?view=screener). If an old process is still running, restart the local API after rebuilding the web app.
2. Select **Stocks**, choose **Add filter**, then choose **Price**. Set **Condition** to **Above** and **Compare with** to **SMA 200D**. Apply.
3. Add **Relative strength index** by searching for **RSI**. Choose **Between**, enter 40 and 65, then apply. Open **Technicals** and click the RSI header to sort. Each selected field stays visible across column views.
4. Switch to **ETFs** and repeat. Returning to **Stocks** restores that screen. Edit a condition by clicking its label, remove it with × or use **Reset** to clear all filters. **Show column** keeps rows with missing values.

Vane combines conditions with AND. The preview counts matches after the other filters, including search, category and quick limits. Comparisons work with a numeric threshold or another value in the same unit group. Ranges include both endpoints. Breakout fields accept Yes or No. The app evaluates the latest pair of values. A greater-than test does not establish when a crossover occurred.

## What changed

| Area | Implementation |
| --- | --- |
| Feed and snapshots | [api.py](../../backend/screener/api.py) defines the two universes, deadlines, cache and local FastAPI route. [feeds.py](../../backend/screener/feeds.py) validates the instrument, prices, volume and date alignment. |
| Daily engine | [metrics.py](../../backend/screener/metrics.py) calculates the market fields, including SPY beta. [technicals.py](../../backend/screener/technicals.py) supplies the other 100 values. Calculations are shared by stocks and ETFs. |
| Filter controls | [catalog.ts](../../web/src/features/screener/catalog.ts) holds units, variants, descriptions and predicate logic. [RuleBuilder.tsx](../../web/src/features/screener/RuleBuilder.tsx) handles search, validation, match previews and edits. |
| Results | [screen.ts](../../web/src/features/screener/screen.ts) applies filters and selects sortable columns. [Screener.tsx](../../web/src/features/screener/Screener.tsx) and [Results.tsx](../../web/src/features/screener/Results.tsx) render the two menus, responsive results and data notices. |
| State | [useScreener.ts](../../web/src/features/screener/useScreener.ts) and [tabCache.tsx](../../web/src/lib/tabCache.tsx) keep each asset's screen and snapshot separate. The current screener leaves [legacy browser storage](import.md) untouched. |

## Data source and limits

Vane reuses its existing Yahoo Finance client for `v8/finance/chart/{symbol}` with `range=2y`, `interval=1d` and `includeAdjustedClose=true`. This feed worked without a paid plan or new key. The [initial audit](market.md) proposed Alpaca, which required an account key. Yahoo is an unofficial dependency with no availability guarantee. Phase 1 ran locally for personal use. The [hosted reader](neon.md#hosted-screener) later added stock and ETF snapshots. No TradingView data or account is needed.

- The stock list is unchanged. ETFs cover broad U.S. and international equities, sectors, style, covered calls, Treasuries, credit and aggregate bonds, and commodities. A fund holding bonds is still an ETF. Single bonds, extended sessions, intraday scans and full-exchange discovery remain outside this release.
- The API validates the returned ticker, USD currency, daily interval and expected instrument type. It checks dates against [Vane’s session calendar](../../backend/market/sessions.py) and uses the last completed exchange close after the publication grace period. A delayed final print can exclude a symbol. The list omits a symbol that lacks a confirmed close unless a matching same-session row is cached.
- Use provider daily OHLC and volume as delivered, with no extra split or dividend adjustment. Corporate actions, feed corrections, the daily aggregation and different warmup lengths can cause differences from other vendors. Adjusted closes are reserved for return, drawdown, Sharpe and beta. The adjusted series does not fill gaps from unadjusted data.
- History starts again after a missing price bar. Missing volume invalidates dependent windows. A zero is a valid share count, but a zero denominator leaves the ratio undefined. Incomplete lookbacks and undefined calculations render as a dash and fail numeric or boolean predicates. A missing SPY date only removes beta windows requiring that date. A Treasury outage affects Sharpe alone.
- The existing stock P/E and quarterly EPS growth fields still use optional Yahoo quote summaries. They sit outside the 58 and stay hidden on ETF screens. Treasury rates use the shared local backtest endpoint.

## Endpoint and cache

`GET /api/screener` defaults to stocks. Use `GET /api/screener?asset=etf` for funds. Use `?refresh=true` on the default route or append `&refresh=true` to a query to request a fresh snapshot. A rule edit, column change, sort or lookback change stays in the browser.

| Response field | Contract |
| --- | --- |
| `asset`, `as_of`, `dates` | `stock` or `etf`, an Eastern session date in ISO format and 127 ordered session dates ending at that close |
| `universe_size`, `rows` | Configured count and returned rows. Each row has `symbol`, `name`, `sector` (ETF category on funds), `price`, `pe`, `eps_growth`, `history` and `metrics`. |
| `history` | Zero to 127 consecutive adjusted closes aligned to the end of `dates`. A 3M return requires 64 closes. A shorter series can still support 1M. |
| `metrics` | Numeric values or null keyed by the common stock ID and optional suffix below. Treat absent fields as unavailable. Price uses the displayed row close even if a missing high or low prevents a complete candle. |
| `stale`, `partial`, `warnings` | Prior snapshot fallback, incomplete feed coverage and human-readable notices. A mathematically undefined single value need not trigger a feed warning. |

The API uses a separate lock and `screener-v2` cache key for each asset and symbol list. Cold loads use up to five workers per batch and a 15-second upstream budget. Price charts come first, then a shared SPY benchmark when needed, then optional stock earnings. Complete results last through the session. An incomplete snapshot is eligible for retry after five minutes. A total feed outage can return a dated stale snapshot up to seven days old. With no usable cache, the API returns 502.

On remount, the browser reuses snapshots for 15 minutes, or five minutes for stale or partial responses. It does not poll. Use **Refresh** to request an update while the screen stays open. The active asset and filters live for the current app session. Refresh failures preserve the prior screen with a warning.

## Calculation details

See [filters.csv](filters.csv) for the individual formulas and [market.md](market.md) for source references. The following choices determine the actual output.

- **Periods.** Uppercase D counts completed trading sessions. Lowercase d denotes calendar days. YTD uses the first trading open of the year. Calendar performance compares a historical open with the last close. The separate 1M, 2M and 3M buttons change trend, adjusted return, drawdown and Sharpe over 21, 42 and 63 sessions.
- **Volume and extremes.** Average volume and price times average volume include the current session. Relative volume excludes it from the baseline. New highs and lows require a strict break of the previous window. Beta uses aligned adjusted daily returns against SPY and needs one more close than returns.
- **Smoothing.** Use the available consecutive history, capped at 512 sessions. EMA and Wilder averages start from the arithmetic mean of the first full period. This affects early ADX and directional readings. Bollinger bands use population standard deviation. Pivots use the prior session, with today's open for Woodie.
- **Ratings.** Use 15 moving-average votes and 11 oscillator votes, then weight their two means equally. The two trend-dependent oscillator votes use the EMA13 slope. Vane shows a numeric score from −1 to +1. Values within ±0.10 are neutral. Magnitudes above 0.50 are strong. See [TradingView’s published conditions](https://www.tradingview.com/support/solutions/43000614331-technical-ratings/). Exact vendor parity has not been established.
- **Comparison precision.** Sort on underlying values with missing entries last. Daily rule comparisons use displayed precision, two decimals except three for ratings and Chaikin money flow, and integer flags. A percentage threshold of 5 represents 5%. A relative volume of 2 represents 2×.

## Filter crosswalk

The unsuffixed stock ID is the common default key on both menus. ETF audit IDs identify the matching source entry. For example, `S097.200` is the 200-session SMA for either asset. A period or line is a selectable output within a filter. Keep previously issued IDs stable.

### Market data · 21 filters and 43 values

| Stock / API | ETF | Filter | Column | Default | Other periods or lines |
| --- | --- | --- | --- | --- | --- |
| `S026` | E018 | Average volume | Avg vol | 10D | `.20` 20D, `.50` 50D, `.90` 90D |
| `S027` | E019 | Beta | Beta | 252D | `.63` 63D, `.126` 126D |
| `S028` | E020 | Change from open % | From open % | Single value | — |
| `S029` | E021 | Change from open | From open | Single value | — |
| `S030` | E023 | Gap % | Gap | Single value | — |
| `S031` | E024 | High | High | Single value | — |
| `S033` | E026 | Low | Low | Single value | — |
| `S034` | E027 | New high | New high | 252D | `.20` 20D, `.50` 50D |
| `S035` | E028 | New low | New low | 252D | `.20` 20D, `.50` 50D |
| `S036` | E029 | Open | Open | Single value | — |
| `S037` | E030 | Performance % | Perf | 30d | `.7` 7d, `.90` 90d, `.180` 180d, `.365` 365d, `.ytd` YTD |
| `S038` | E031 | Price | Price | Single value | — |
| `S039` | E032 | Price × average volume | Avg liquidity | 10D | `.20` 20D, `.50` 50D, `.90` 90D |
| `S040` | E033 | Price × volume (turnover) | Turnover | Single value | — |
| `S041` | E034 | Price change % | Change % | Single value | — |
| `S042` | E035 | Price change | Change $ | Single value | — |
| `S043` | E036 | Relative volume | Rel vol | 10D | `.20` 20D, `.50` 50D, `.90` 90D |
| `S045` | E038 | Volatility | Volatility | 1D | `.7` 7d, `.30` 30d |
| `S046` | E039 | Volume | Volume | Single value | — |
| `S047` | E040 | Volume change % | Vol Δ % | Single value | — |
| `S048` | E041 | Volume change | Vol Δ | Single value | — |

### Technicals · 37 filters and 100 values

| Stock / API | ETF | Filter | Column | Default | Other periods or lines |
| --- | --- | --- | --- | --- | --- |
| `S066` | E059 | Aroon | Aroon | Up | `.down` Down |
| `S067` | E060 | Average daily range | ADR 14 | Single value | — |
| `S068` | E061 | Average daily range % | ADR % 14 | Single value | — |
| `S069` | E062 | Average directional index | ADX 14 | Single value | — |
| `S070` | E063 | Average true range | ATR 14 | Single value | — |
| `S071` | E064 | Average true range % | ATR % 14 | Single value | — |
| `S072` | E065 | Awesome oscillator | AO | Single value | — |
| `S073` | E066 | Bollinger Bands | BB | Middle | `.upper` Upper, `.lower` Lower |
| `S074` | E067 | Bull bear power | BBP | Combined | `.bull` Bull, `.bear` Bear |
| `S076` | E069 | Chaikin money flow | CMF 20 | Single value | — |
| `S077` | E070 | Commodity channel index | CCI 20 | Single value | — |
| `S078` | E071 | Directional movement index | DMI 14 | +DI | `.minus` −DI |
| `S079` | E072 | Donchian channels | Donchian | Middle | `.upper` Upper, `.lower` Lower |
| `S080` | E073 | Exponential moving average | EMA | 20D | `.10` 10D, `.30` 30D, `.50` 50D, `.100` 100D, `.200` 200D |
| `S081` | E074 | Hull moving average | HMA 9 | Single value | — |
| `S082` | E075 | Ichimoku cloud | Ichimoku | Conversion | `.base` Base, `.a` Span A, `.b` Span B, `.leadingA` Leading A, `.leadingB` Leading B |
| `S083` | E076 | Keltner channels | Keltner | Middle | `.upper` Upper, `.lower` Lower |
| `S084` | E077 | Momentum | MOM 10 | Single value | — |
| `S085` | E078 | Money flow index | MFI 14 | Single value | — |
| `S086` | E079 | Moving average convergence divergence | MACD | Line | `.signal` Signal, `.histogram` Histogram |
| `S087` | E080 | Moving averages rating | MA rating | Single value | — |
| `S088` | E081 | Oscillators rating | Osc rating | Single value | — |
| `S089` | E082 | Parabolic SAR | SAR | Single value | — |
| `S090` | E083 | Pivot points Camarilla | Camarilla | Pivot | `.r1` R1, `.s1` S1, `.r2` R2, `.s2` S2, `.r3` R3, `.s3` S3, `.r4` R4, `.s4` S4, `.r5` R5, `.s5` S5 |
| `S091` | E084 | Pivot points Classic | Classic | Pivot | `.r1` R1, `.s1` S1, `.r2` R2, `.s2` S2, `.r3` R3, `.s3` S3, `.r4` R4, `.s4` S4 |
| `S092` | E085 | Pivot points DeMark | DeMark | Pivot | `.r1` R1, `.s1` S1 |
| `S093` | E086 | Pivot points Fibonacci | Fibonacci | Pivot | `.r1` R1, `.s1` S1, `.r2` R2, `.s2` S2, `.r3` R3, `.s3` S3 |
| `S094` | E087 | Pivot points Woodie | Woodie | Pivot | `.r1` R1, `.s1` S1, `.r2` R2, `.s2` S2, `.r3` R3, `.s3` S3, `.r4` R4, `.s4` S4 |
| `S095` | E088 | Rate of change | ROC 10 | Single value | — |
| `S096` | E089 | Relative strength index | RSI 14 | Single value | — |
| `S097` | E090 | Simple moving average | SMA | 20D | `.10` 10D, `.30` 30D, `.50` 50D, `.100` 100D, `.200` 200D |
| `S098` | E091 | Stochastic | Stoch | %K | `.d` %D |
| `S099` | E092 | Stochastic RSI | Stoch RSI | %K | `.d` %D |
| `S100` | E093 | Technical rating | Tech rating | Single value | — |
| `S101` | E094 | Ultimate oscillator | UO | Single value | — |
| `S103` | E096 | Volume-weighted moving average | VWMA 20 | Single value | — |
| `S104` | E097 | Williams percent range | Williams %R | Single value | — |

## Verification record

The production web build succeeded. The full local runs passed 600 Python tests and 468 web tests. The audit verifier confirmed 491 menu entries. The offline contract checks the 58 stock and ETF ID pairs in this guide, and the live check compares field names and suffixes against the web catalog.

The December 29, 2026 local check used the December 28 close. Initial Yahoo probes returned 500 daily bars each for AAPL, SPY and JAAA. Both complete snapshots had 44 rows, 143 populated values per row, and no stale or partial flags. The example above returned 24 stocks and 15 ETFs in both the browser and the API check. Counts change with the session. The desktop table and narrow mobile layout were checked with real data.

The [offline backend suite](../../tests/screener/) exercises calendar alignment, insufficient history, missing/zero volume, benchmark gaps, timeouts, stale fallback, partial retries, both asset types and all 58 audited keys. Technical fixtures include independent TA-Lib reference values. No TA-Lib installation is needed at runtime. [UI tests](../../web/src/test/Screener.test.tsx) and [rule tests](../../web/src/test/screenerRules.test.ts) exercise edits, sorting, missing values, snapshot isolation and request counts.

Run from the repo root after installing dependencies.

```sh
uv run --locked --extra dev pytest
npm --prefix web test
npm --prefix web run build
uv run --locked python docs/screener/verify.py
```

For the optional live integration check, start Vane locally and run the following in another terminal. The script reads both snapshots through the local API. A cold server may contact Yahoo. It reports missing values and exits nonzero for an incomplete or stale snapshot or a field absent across an entire menu.

```sh
node --experimental-strip-types docs/screener/check_phase1.mjs
```

When extending a field, update the backend calculation, UI catalog, crosswalk and regression tests together. Revisit the cache namespace when changing saved output semantics. To expand the universe, update the groups in `api.py`, recheck instrument metadata and measure cold-load coverage within the request budget.
