# Vane screener · Developer guide

**December 29, 2026 · Local app · Stocks, ETFs and bonds**

[Open the screener](http://127.0.0.1:8765/?view=screener) · [Coverage by filter](coverage.csv) · [Implementation register](implementation.csv) · [Original feasibility audit](README.md)

**The screener offers 349 of the 491 audited entries** across 189 stock, 81 ETF and 79 bond filters. The original audit mapped 473. The [filter review](filter-review.md) lists the 124 retired entries and the reasons for each removal. The remaining 18 have no verified automated source. [The original follow-up](follow-up.md) preserves measurements for the initial 82 gaps.

Including Vane's own fields, the pickers offer **198 stock filters and 96 ETF filters**. Both use regular-session data and share the same set of technical indicators. **Add column** and **Add filter** share a catalog. **Compare with** lists only [related fields](filter-review.md#stock-and-etf-comparisons) for the selected period, line and condition. LQD retains Call terms and source links.

## Stock and ETF listing coverage

The default tables now cover the [NYSE and Nasdaq stock directories and U.S. ETF listings](listings.md). The lists refresh from Nasdaq Trader. The app verifies the complete exchange response and keeps only stocks and ETFs with a finite, positive regular-session price. Search, filters, sorting, counts and detail scans use that set, including symbols outside the viewport. A ticker can reappear on refresh when its price returns. A missing quote can reflect coverage or a feed error. It does not establish illiquidity.

| Default market | Listings on Dec 29 | Visible with Dec 28 price | Hidden |
| --- | ---: | ---: | ---: |
| NYSE stocks | 2,527 | 2,504 | 23 |
| Nasdaq stocks | 3,529 | 3,393 | 136 |
| **Combined stocks** | **6,056** | **5,897** | **159** |
| **U.S. ETF listings** | **5,837** | **5,295** | **542** |

The ETF screen includes Nasdaq, NYSE, NYSE Arca, Cboe BZX and TXSE. It follows the directory ETF flag, excludes explicit notes and includes some exchange-traded products such as commodity trusts. The stock list includes common and preferred shares, ADRs and other equity classes, with name and symbol checks to remove non-stock issues. See [exchange counts](directory-coverage.csv), [bulk quote definitions](market-quotes.md) and [fund reference fields](etf-directory.md). Coverage changes with the feeds.

**Try it.** Choose **Add filter → Security info → Exchange → NYSE**. The December 29 screen returned 2,504. Clear the filter and search for **F** to rank Ford first. In the ETF screen, **Low expenses** returned 434 matches in this snapshot. A missing expense ratio stays blank and fails a rule requiring it.

## Original filter verification sample

This historical table includes the 124 retired entries. The counts measure methods and sample coverage before the picker cleanup.

| Menu | Audited | Automated path | At least one value | Unavailable |
| --- | ---: | ---: | ---: | ---: |
| Stocks | 261 | 260 | 258 | 1 |
| ETFs | 121 | 120 | 117 | 1 |
| Bonds | 109 | 93 | 92 | 16 |
| **Total** | **491** | **473** | **467** | **18** |

The run used no supplemental imports. The fixed regression sample uses [44 stocks](reference-stocks.txt) and [44 ETFs](reference-etfs.txt) at the December 28 close to keep the measurements comparable. The application uses the full exchange lists above. For bonds it counted an entry once if any Treasury or either corporate holdings list had a value. Observations include valid zero and false values. The separate LQD and HYG columns carry their own dates and counts. A blank populated count marks an unavailable field, recorded as CSV-only in the original audit. A zero means no observation in that list, which also applies to fields specific to a different bond list. Detailed observations appear in [coverage.csv](coverage.csv).

- **Daily data** covered all 143 original outputs for each of 88 symbols. Price above the 200-day SMA together with 14-day RSI between 40 and 65 yielded 24 stocks and 15 ETFs on that date. The current stock and ETF menus share 43 daily filter families with 100 selectable values, plus relative volume at close, candlestick pattern, VWAP and five-minute RSI.
- **Treasuries** returned 465 CUSIPs on December 29, including 455 monthly balances and 180 historical buyback yields. The Fed curve supported 173 F-spreads and Z-spreads and 135 G-spreads. Maturity on or after January 1, 2050 returned 35 issues.
- **Corporate holdings** used December 28 issuer files. LQD returned 3,214 positions. HYG returned 1,326 of 1,328 fixed-income lines. One excluded position had matured and one had zero price. Four retained HYG positions lacked usable yields and duration. These are fund positions. A security may occur in both portfolios.
- **Six mapped entries** lacked observations in those lists. Pre-market and post-market volumes S055, S065, E048 and E058 failed the volume checks. E102 needs a fund with a reviewed signed daily target. A separate API test with explicit symbols returned +3× for TQQQ, −3× for SQQQ and +3× for SOXL. The Treasury FRN reset B077 needs a qualifying announced reset.
- **Outside the count**, Vane adds dates, context fields, 5-minute RSI, portfolio weights and fund-reported prices, yields and durations. For example B028 uses an accepted Treasury buyback and B922 uses a fund report. This separation keeps the time basis visible. Picker totals differ from the audit because of these extras and the active bond list.

## Reproduce a screen

1. Use the [local setup](../../README.md#run-locally) and open **Screener**. The stock table appears immediately. Click **Stock Screener** to switch to **ETFs** or **Bonds**. Click **US** to choose all US stocks, the S&P 500 or the Nasdaq-100. The ETF menu covers all US exchanges. Switching lists resets the filters. Index membership returned 503 and 101 tickers on the check date. Large lists load in batches and can encounter rate limits.
2. Choose **+ Add filter** or press **Shift+F**. Type a name, abbreviation or audit ID, or browse a category. For a crossover choose **Price**, **Crossed above**, then **SMA 200D**. A crossover requires current and previous daily observations. Click **Apply**, click the chip to edit, or use its **×** to remove. Undo and redo work within the current list.
3. Use the **+** at the end of the header or **Table → Add column** to inspect values without restricting matches. The picker shows availability after other conditions. Enter percentages in points. The **Performance** tab holds the return, drawdown and Sharpe windows. The search icon in the first header finds symbols and names.
4. Click **Treasuries** in **Bond Screener** to switch to **LQD holdings** or **HYG holdings**. In LQD try **Fund YTM** at least 5.5%. The December 28 check produced 2,775 matches. Choose **Call terms** to inspect prospectuses for supported issues. Corporate IDs are fund-specific because the workbooks omit CUSIPs. Treasury issues use CUSIPs.
5. The first row of presets includes **All stocks** and **Most capitalized**. Choose a preset to load its rules. Use **Reset** beside the filters to return to the default screen.
6. Use the asset selector above the preset name to change markets. The Symbol or Bond header shows the live match count. Stock and ETF directory scans have no running counter. A secondary row appears only for a data warning or index loading progress. The API still returns the snapshot date in `as_of`.

## Interaction and logos

The screener uses Vane’s dark green surfaces, gold accents and dropdowns. The header shows the preset name, Undo and Redo. The filter row contains the market selector, editable chips and Add filter. Table, More and the other choice menus size to their labels. Filter editors keep space for inputs. [Legacy storage notes](import.md) cover previously saved screens, symbols and CSV fields.

Desktop rows are 46px tall and use 14px Geist for names and prices. Tabular numerals align digits across rows. Stocks and ETFs keep the logo, ticker and name in 328px, followed by a price column of at least 122px. Its width accounts for the largest formatted price in the matching set and the USD label. This keeps the currency visible for six-digit prices. Long names end in an ellipsis. Hover to see the full name. Only the following metrics share extra space on wide screens. Bonds show the instrument or issuer and its CUSIP or fund holding ID on one line. When the Maturity column is present, Treasury rows show the date there only.

Stocks, ETFs and bonds start with up to 50 visible matches. The table reveals up to 50 more near the scroll boundary. Stock and ETF filters and sorts automatically check the full eligible directory. The **loaded** label shows a provisional count. The checked count tracks progress independently of the number of matches. **Pause** cancels the in-flight request and **Resume** continues from the saved rows. After a provider failure, **Retry unchecked** preserves completed work.

- [Results.tsx](../../web/src/features/screener/Results.tsx) uses `@tanstack/react-virtual` inside the scrollable results panel. It measures rows and keeps eight extra rows on each side. Spacer rows preserve the height of the batches already revealed. Changing the search, filters or sort returns to the first batch. Desktop columns keep the same widths as values change. Resizing or changing columns remeasures the stacked mobile cards.
- [useMarketScan.ts](../../web/src/features/screener/useMarketScan.ts) reads the required daily fields for the full screen, requests prior values for crossovers and fills uncached rows in groups of up to 15. A display-only column can still request visible rows when scrolling settles. The scanner retries omissions once, keeps the results of partial batches and stops on provider throttling. Returns and Sharpe are calculated only when needed for a directory screen.
- [RuleBuilder.tsx](../../web/src/features/screener/RuleBuilder.tsx) uses Vane’s [Dropdown](../../web/src/components/Dropdown.tsx) for conditions, comparisons, periods and yes/no choices. Its list opens outside the editor so long menus can scroll. Escape closes the list first, then the editor.

[ListingLogo](../../web/src/features/screener/ListingLogo.tsx) renders a centered circle with a stable aspect ratio. Stock images can come from the validated Yahoo brand CDN or [LogoAPI](https://logoapi.sh/docs). Named ETF families reuse sponsor icons, with public site icons or [ticker images](https://site.financialmodelingprep.com/developer/docs/company-image-api) as fallbacks. A tiny wordmark cannot serve as an icon. The component rejects extreme aspect ratios and keeps a two-letter monogram if the sources fail. The browser requests logos lazily from third-party hosts with no referrer. URLs can reveal a ticker or sponsor, and branding can change.

## Sources and definitions

| Area | Data and implementation | Limits and interpretation |
| --- | --- | --- |
| [Daily prices and technicals](phase-1.md) | Yahoo daily chart bars, SPY benchmark, Vane session calendar and Treasury rates. [Daily calculations](../../backend/screener/metrics.py) and [technicals](../../backend/screener/technicals.py) | Completed U.S. closes. The 1M, 2M and 3M selector changes return, drawdown, Sharpe and trend independently of indicator lookbacks. |
| [Session calculations](../../backend/screener/sessions.py) | Five-minute Yahoo chart bars and daily candle geometry. Relative volume at close divides final-slot volume by the average of ten previous matching slots. VWAP weights typical prices by volume. RSI 14 starts at the session open. | VWAP and intraday RSI require complete regular-session bars. Relative volume at close appears under Market data. The screener does not request pre-market or post-market bars. |
| [Issuer identity](registration.md) | Yahoo quote summary, reported earnings timestamps, current index membership and reviewed SEC records for 44 reviewed tickers | A single observed U.S. venue is a limited alternative for a primary listing. No historical membership reconstruction. |
| [Stock statements and estimates](issuers.md) | Annual, quarterly and trailing Yahoo financial series, summary and distribution data. Dates S900–S903 identify trailing, annual, forecast and balance periods. | Reporting currencies and periods must align. The 20 [modeled scenarios](estimates.md) remain documented for the original audit only. S120 uses matched bank revenue and credit-loss provisions. |
| [ETF profiles and distributions](funds.md) | Yahoo summaries, price and distribution events, iShares data and reviewed fund mandates | NAV, portfolio data, costs and distributions can have different dates. Inverse and leveraged objectives apply to the stated daily period. |
| [Treasury issues](treasuries.md) | TreasuryDirect, Fiscal Data auctions, monthly balances, settled buybacks and Federal Reserve curves | Event dates vary across issues. Terms, auction yields and buyback yields are separate. Risk measures are calculated for supported nominal coupons. |
| [Corporate holdings](corporates.md) | Dated iShares LQD and HYG files, U.S. dollar fixed-income lines passing identity and price checks | Sector is an industry proxy. Valuations and yields are fund-reported. No inference of credit rating or executable bid and ask. |
| [Reference data](cfi.md) and [offering records](offerings.md) | Reviewed ESMA classifications, issuer and SEC disclosures, tax documents and U.S. fund registrations | Limited to verified instruments. Holder counts refer to holders of record. |
| [SPUS and issuer guidance](supplement.md) | Sponsor positions and reviewed earnings releases | Positive portfolio membership only. Issuer-defined adjusted guidance carries an explicit fiscal period. |
| [Survey](treasury-extra.md) | TreasuryDirect FedInvest survey prices, derived offers and yields | Historical reference values only. |
| [Issue terms](indentures.md) | Final SEC prospectuses and issuer impact reports | Exact matches only. Terms refer to issuance. Later amendments require review. The [credit](credit.md) and [guarantee](support.md) measurements are historical. |

## API and loading behavior

The [Neon PostgreSQL guide](neon.md) covers the live daily publisher, recovery, scheduling, schema and SQL checks. The local stock and ETF directories read the current Neon publication. SQLite keeps a local copy of calculated pages. The [GitHub Actions publisher](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) is scheduled to refresh both directories together 20 minutes after a regular or early close. Open screener tabs check three minutes later or when visible again.

**Integration check** · The initial Neon load included 6,056 stocks and 5,837 ETFs. The two live endpoints returned matching totals and 11,192 positive prices. History and detail reads restored missing local entries from Neon for each asset class. On December 29, 2026, a [manual GitHub run](https://github.com/K23K-dev/vane/actions/runs/52511032150) fetched fresh data for the December 28 close. PostgreSQL and both live endpoints confirmed 5,897 priced stocks and 5,298 priced ETFs across 11,893 listings. The [second run](https://github.com/K23K-dev/vane/actions/runs/52511230370) confirmed the same session without changing either publication timestamp. The Windows screener task was removed after the first successful cloud publication. The first scheduled after-close run is still to come as of this check. Tests covered skipped holidays, early closes, missed sessions, concurrent processes, failed providers and automatic tab rollover. The full local Python suite passed 990 tests and [public CI](https://github.com/K23K-dev/vane/actions/runs/52511013015) passed. The earlier web check passed 532 tests and the production frontend built successfully.

All routes are local GET requests registered in [backend/main.py](../../backend/main.py). The [router](../../backend/screener/api.py) uses the existing disk cache. Upstream requests cover prices, profiles, financials, holdings, public disclosures and reference files. No TradingView session, scrape or filter endpoint is involved.

| Route | Contract |
| --- | --- |
| `/api/screener` | Stock directory by default. Use `asset=etf` for funds. The directory object records venue totals, file date, price count and bulk filter keys. |
| `/api/screener/market-cache?asset=stock&kind=history&as_of=2026-12-28` | Read already calculated history or details from the [SQLite index and shared Neon cache](market-cache.md). Use the session from the directory. A cache read never contacts upstream providers. |
| `/api/screener/market-cache?asset=etf&kind=history&fields=S027,S027.63,S027.126&as_of=2026-12-29` | Read all three Beta periods for checked ETFs. Add `previous=true` to include prior-session values. |
| `/api/screener/market-page?asset=stock&kind=history&symbols=GME,F&as_of=2026-12-28` | Pass `as_of` from the base screener response. Use history for indicators and returns, details for profile, statement and session data. Each call accepts up to 15 symbols from that dated exchange snapshot. |
| `/api/screener?symbols=MSFT,BRK.B` | Explicit custom or index batch of up to 50 tickers. The app normalizes share classes. Only matching instruments with confirmed closes qualify for these particular lists. |
| `/api/screener/universe?index=nasdaq100` | Also accepts `sp500`. Returns current tickers from the shared constituent-table loader with a 24-hour cache. |
| `/api/screener/details?asset=stock&symbols=MSFT,BRK.B&as_of=2026-12-28&offset=0` | Use the date and same symbol list as the base response. Follow `next` until null. Each page covers up to 15 rows. Items are keyed by ticker with metrics, retrieval timestamp and unavailable source groups. A changed or absent base snapshot gives HTTP 409. |
| `/api/screener?asset=bond` | Treasury snapshot. Add `fund=LQD` or `fund=HYG` for dated corporate holdings. Bond screens receive the entire list and render the visible range locally. |

The [directory loader](../../backend/screener/market.py) joins the exchange list to bulk quotes, which took seven quote requests per asset in this check. The API retains the full listing set for refresh and diagnostics. The UI excludes unpriced stocks and ETFs before caching. An entirely unpriced response triggers an error and preserves any previous snapshot. The [scan hook](../../web/src/features/screener/useMarketScan.ts) applies search and bulk conditions first. For an advanced filter or sort it reads SQLite and fills gaps from Neon. Compact queries track coverage per field and recheck the index during long scans to pick up new batches. The in-memory cache survives filter edits, resets and switches between stocks and ETFs. Changing the session or refreshing the directory revalidates the data. Cold lookups depend on provider speed and limits.

**Beta** uses adjusted daily returns against SPY. The default 252-session window needs 253 contiguous matched closes. The shorter 126- and 63-session variants are separate choices. The first Beta request fetches all three periods. Editing a threshold or changing periods reuses those values. The browser keeps an absent listing distinct from a checked listing with a null result. [Rolling history](market-cache.md#rolling-history) and [scheduled runs](refresh.md#schedule) reduce the number of histories fetched during interactive scans.

The [result calculation](../../web/src/features/screener/screen.ts) counts a missing observation once per eligible row after search and applicable conditions. Display-only columns and unrelated tickers cannot inflate the count. A filter or sort retries only omitted symbols and relevant source failures once per batch. While checks are pending or incomplete, the missing count stays hidden. A failed request can leave partial results. An empty, successfully checked value can count as missing.

The screener loads daily and detail data for index lists in batches. The API still accepts explicit symbols for scripts. The market menu only offers built-in lists. Rows can enter the results as the required data arrives. The interface reports omitted tickers, missing observations, partial data and stale snapshots. Sorting keeps unavailable values last in both directions. Rules combine with AND. Text values within one rule combine with OR. Numeric rules use the precision shown by the detailed value. Sorting uses unrounded values.

The [loader](../../web/src/features/screener/useScreener.ts) cancels obsolete requests on list changes and separates snapshots by asset. The browser normally reuses snapshots for 15 minutes, or five minutes for incomplete or stale data. Manual refresh requests `refresh=true`. The daily API allows a seven-day fallback when feed retrieval fails. [Detail cache keys](../../backend/screener/details.py) include the date, ticker, asset, close and group. Same-session fallback after an upstream error is flagged. See the bond guides for their separate cache periods.

## Maintaining the catalog

The [original catalog](filters.csv) and [source register](sources.csv) preserve the feasibility work. `Daily` in [implementation.csv](implementation.csv) means the shared daily engine. `Mapped` means a backend registry provides a defined method. `Retired` preserves the 34 stock and ETF entries for extended hours in the audit without generating browser fields or import options. `Import only` is a historical designation for a field without an automated source. The screener omits those fields. Search the `display` and `method_or_gap` columns for substitutions. Shared ETF entries use the corresponding stock calculation key. The browser also accepts the original ETF ID when searching.

Edit the relevant Python registry and [catalog generator](../../scripts/build_screener_catalog.py), then regenerate [extended.ts](../../web/src/features/screener/extended.ts) and the implementation register. The original daily families and their variants are in [catalog.ts](../../web/src/features/screener/catalog.ts). Keep the raw registry for audit scripts. Use `pickerMetricsFor` and `pickerFields` in interactive controls. Their shared predicate `isSelectableMetric` excludes retired and import-only entries. When changing bond coverage, review the list-specific filters in that file and presets in [screen.ts](../../web/src/features/screener/screen.ts). Update the coverage checks and guide whenever an unavailable field gains an automatic source.

Run from the repository root. Install the updated web dependencies with `npm --prefix web ci` before building.

```sh
uv run --locked python -m scripts.build_screener_catalog
uv run --locked python docs/screener/verify.py
uv run --locked --extra dev pytest -q
npm --prefix web test -- --maxWorkers=4 --testTimeout=20000
npm --prefix web run build
```

The following optional checks contact free feeds or reuse the local cache. Run the Node checks while the local server is running. The [measurement script](../../scripts/check_screener.py) records counts and definitions in coverage.csv and writes the original cohort to follow-up.csv beside it. Neither file exports the underlying securities. Add `--refresh` only when a new upstream fetch is needed.

```sh
uv run --locked python -m scripts.check_market_directory
uv run --locked python -m scripts.check_screener --csv docs/screener/coverage.csv
node --experimental-strip-types docs/screener/check_phase1.mjs
node --experimental-strip-types docs/screener/check_expanded.mjs
```

**UI verification** · The earlier layout check passed the production build and all 526 web tests at that point. At 1280px and 1800px, the price remained aligned across stock and ETF views. At 1280px, Table measured 129px wide and More measured 105px. The full 884,805.00 USD price fit on desktop and on a 390px mobile viewport. The default Beta ≥ 1 filter restored 672 matches from SQLite at the check. Reset retained 2,027 loaded 252-day values. [Review findings](filter-review.md) document the removals, price eligibility and scan fixes. [Menu tests](../../web/src/test/ScreenerSaved.test.tsx) cover built-in choices across stocks, ETFs and bonds and confirm the custom list option and filter warning are absent. At 1280 × 720, the stock table grew from 50 to 100 to 150 matches as the viewport approached each boundary. The Treasury table reached all 465 issues and stopped after the final 15. Both the default Treasury and LQD tables fit the 998px results area. At 390px wide, ETF and corporate bond cards displayed without horizontal overflow. [Directory tests](../../web/src/test/ScreenerDirectory.test.tsx) check scroll position, partial batches, bulk filtering, sparse matches, optional full ranking, interrupted requests, SQL restoration and reuse across tab switches. [Interface tests](../../web/src/test/Screener.test.tsx) check chart links, untouched legacy storage and Treasury maturity labels.

**Data verification** · All 933 Python tests passed. The live menu check found at least one value for 247 stock, 129 ETF, 81 Treasury, 34 LQD and 19 HYG picker entries, including Vane extras. The directory checks validated the listing, venue and price counts. Regression checks validated emitted keys, formatting and comparisons across all five lists.

These feeds are for local research. Yahoo interfaces are unofficial and can change or throttle. The service does not provide point-in-time fundamentals, a complete global security master, live fixed-income market quotes or automatic access to proprietary ratings. Review source permissions before distributing any data or enabling hosted access.
