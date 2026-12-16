# Vane

A dashboard for tracking U.S. markets, earnings, options strategies and Bitcoin, with a stock screener and portfolio backtester. [Open Vane](https://vane.k23k.dev).

## Public research tools

**[Screener](https://vane.k23k.dev/?view=screener)** filters a fixed sample of up to 497 issuers using original SEC 10-K figures. The header shows the filing cutoff for the data you are viewing. Search or sort, compare growth, profitability, ROIC and leverage, and open any company to see the annual results and links to its filings. Stars save a watchlist in the browser. The sample does not track current index membership or prices.

The public Quality score uses the first five factors in the local Quality table below. It rescales 90 possible points to 100 and requires all five inputs. Share dilution needs split history, so the public calculation omits it. Financials and real estate have different capital structures and are left unscored. Gaps in comparable filing data leave some metrics blank.

**[Backtest](https://vane.k23k.dev/?view=backtest)** starts with the C Fund and a 60% C / 40% F allocation. Choose among 16 [Thrift Savings Plan funds](https://catalog.data.gov/dataset/share-price-data), or compare selected stocks and ETFs in the historical archive. The 45 archive series end November 10, 2017. Use **Compare SPY & QQQ** for a historical example. To use other tickers or newer prices, choose **Import price history** and select files such as `NVDA.csv` with `Date` (YYYY-MM-DD) and `Adj Close` columns. Select the imported tickers in Allocations. Imported histories stay in the browser tab and take precedence over matching archive symbols until reload.

### Public data and updates

- The browser reads [SEC filing data](https://www.sec.gov/about/webmaster-frequently-asked-questions) from the [weekly snapshot](https://k23k-dev.github.io/vane/sec-fundamentals.json). If the file cannot be loaded, it uses the bundled October 4, 2026 snapshot in `web/public/data/sec-fundamentals.json`. The initial build used [archived Company Facts](https://huggingface.co/datasets/DenyTranDFW/edgar_xbrl_companyfacts/tree/e4088db1b10363c29719508935991a851587d17c) and [SEC submissions](https://huggingface.co/datasets/syncster-data/economic-data/blob/10990903244941e14a354db9882057f32968a2a7/sec/README.md).
- The historical sample uses daily closes adjusted for splits and dividends from Boris Marjanovic’s [Huge Stock Market Dataset, v3](https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs) ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)). The earliest series start in 1990. Missing sessions stay missing. Rebuild with `python -m scripts.build_price_archive path/to/archive.zip`.
- The hosted API checks [TSP share prices](https://www.tsp.gov/data/fund-price-history.csv) and the Federal Reserve Board’s [three-month Treasury series via FRED](https://fred.stlouisfed.org/series/DGS3MO). Bundled observations run through December 15 and December 14, 2026 respectively. If a provider fails, Vane uses those observations and can extend yields with the [Treasury's daily curve](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics). The last shared close appears above the results.
- The public tools require no sign-in or subscription. Static files are served from the CDN. Successful fund and rate requests can be cached for one hour. Personal-use stock-price queries and the full scan remain local.

### GitHub Actions

[CI](https://github.com/K23K-dev/vane/actions/workflows/ci.yml) runs on pull requests, pushes to `main` and manual dispatch. It runs pytest and Vitest, type-checks and builds the public dashboard, then exercises FastAPI with external data providers offline. It only reads the repository. Vercel deploys pushes to `main` independently.

[Refresh SEC screener](https://github.com/K23K-dev/vane/actions/workflows/refresh-sec.yml) runs on Saturdays at 10:23 UTC and can be started from **Run workflow** on `main`. Set the Actions secret `SEC_USER_AGENT` to a descriptive name and contact email per the [SEC access guidelines](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). Under **Settings → Pages**, select **GitHub Actions** as the source. Only the generated JSON goes to Pages. The workflow never writes to Git or triggers a Vercel deployment.

Each run checks the original sample against SEC submissions through the previous Eastern calendar day. Issuers missing results for a newer filing are omitted and retried next time. A download error, inconsistent identifiers, duplicate issuers or coverage below 95% stops publication and leaves the last successful snapshot in place. To check a refresh locally, set `SEC_USER_AGENT` in the environment and run `uv run python -m scripts.build_public_fundamentals --refresh web/public/data/sec-fundamentals.json --output screen.json`.

## Using Vane

**Market** shows SPY and QQQ closes, S&P 500 and Nasdaq-100 implied volatility (VIX and VXN), the effective federal funds rate, the 10-year Treasury yield, the 10-year minus 2-year spread, monthly Shiller P/E, and sector breadth. Select an indicator to explore its history and observation date. Each series updates on its own publication schedule.

- **CNN Fear & Greed** shows the daily score on a 0–100 scale and the published sentiment rating. Select it to compare any day with the previous close, a week earlier and 30 days earlier. The [free community archive](https://github.com/whit3rabbit/fear-greed-data) updates after the US market close. Vane uses the CNN data beginning February 1, 2021. A delayed reading shows its date, and a reading older than seven calendar days drops out. The other indicators refresh independently if the archive is unavailable.
- **SPY and QQQ drawdown** show how far each ETF closed below its highest closing price over the trailing 52 weeks. A reading of 0% means the close reached or matched that high. Select a tracker and explore the chart to see each day's close, rolling high and most recent high date. The calculation uses the existing Yahoo Finance ETF closes and requires at least 240 valid sessions with coverage back to the start of the window. Changing the chart range keeps the same 52-week lookback.
- **SPX dip signals** checks the five Signals presets at the latest SPX close. Each preset shows whether it qualifies or which thresholds remain. SPX distance is the percentage move from the latest close to the cutoff, holding the 52-week high fixed. VIX distance is in index points. A close exactly at a threshold still needs to cross it. Combined presets require SPX and VIX closes from the same session. Select a preset to study its history in Signals.
- **Volatility percentiles** on VIX and VXN compare the selected close with earlier closes in the prior year, prior five years and all available history. A percentile of 80% means 80% of those earlier closes were lower. Hover or use the arrow keys to move through history. Changing the chart range keeps the same comparison windows. A dash means there is too little history.
- **Valuation percentiles** show the share of earlier monthly Shiller P/E readings below the selected reading over the prior 10 years, 30 years, and all available history. Move across the chart or use the arrow keys to see the comparison as of another month. A dash means the period has insufficient history.
- **Margin debt** tracks [FINRA customer margin balances](https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics) from January 1997. The overview shows dollars and the monthly change. The chart compares annual debt growth with SPY price growth using each month's last close. The gap is debt growth minus SPY growth in percentage points. The 10-year percentile counts the share of the preceding 120 annual debt growth readings below that month's rate. Switch to **Balance** for dollar history. FINRA reports with a lag and covers only one form of leverage.
- **Candlesticks** are the default for SPY, QQQ, VIX and VXN when the source supplies open, high, low and close prices. Select **1M** for daily candles. Wider ranges group sessions to fit the chart. Hover, tap or use the arrow keys to read each candle’s prices, dates and percentage change from open to close. Gaps mark periods with incomplete prices. The area chart shows all available closes. The browser remembers your chart type.
- **Chart ranges** start at five years for daily indicators when available. Select **All** for the full history from the current source. Shiller P/E opens with its full monthly history.
- **Sector breadth** counts how many of the 11 sector ETFs closed above their own 50-session moving average. It requires all 11 ETFs to have matching closes. The sector table also counts gains and losses for the selected period. Select an ETF ticker to chart it.
- **Economic calendar** previews the next five events. Open **Full schedule** to filter up to six months of CPI, jobs, PPI, advance retail sales, initial jobless claims, GDP, PCE inflation, and FOMC decisions. Times are Eastern. Unpublished times show as **Time TBD**. Each event links to its source.

**[Signals](http://127.0.0.1:8765/?view=signals)** finds past SPX sessions matching every enabled filter and shows how SPX performed afterward. Filters stay in place when you switch tabs. Older Historical conditions bookmarks open Signals automatically.

- **SPX** uses daily [S&P 500 price index closes](https://finance.yahoo.com/quote/%5EGSPC/history/) from January 3, 1928. [S&P Dow Jones Indices](https://www.spglobal.com/spdji/en/indices/equity/sp-500/) reconstructs the history before the index launched on March 4, 1957. The drawdown filter needs 52 weeks of history. Coverage checks account for the [March 1933 bank holiday](https://economics.yale.edu/sites/default/files/2023-11/Signals%26Stigmas.pdf#page=14) and [four-day trading weeks in 1968](https://s3.amazonaws.com/armstrongeconomics-wp/2013/07/NYSE-Closings.pdf#page=12).
- **Volatility** uses [Cboe VXO via FRED](https://fred.stlouisfed.org/series/VXOCLS) for 1986–89 and [Cboe VIX](https://www.cboe.com/tradable_products/vix/vix_historical_data) from 1990. VXO is a proxy based on S&P 100 options. The same threshold applies to both. With this filter enabled, the chart starts at the first shared session. The study still uses earlier index closes to calculate the rolling high. If the VXO archive is unavailable, the chart flags the shorter VIX-only study. The separate VIX chart and percentiles in Market use only VIX.

Under **Filters & presets**, compare 5%, 10% and 15% dips, or require VIX above 25 for a 10% dip and above 30 for a 15% dip. Selecting a preset fills the editable filters and leaves the overlap setting unchanged. Choose **Custom filters** to return to your last custom setup during the session. **Reset** restores the 10% dip with VIX above 25 and excludes overlapping periods.

The 5%, 10% and 15% presets show **Small add**, **Regular add** and **Larger add** respectively. VIX variants share the same label. Market shows the deepest active level.

Enter a positive drop from the highest close in 52 weeks. **Down more than 10%** includes a 12% pullback. **Down less than 10%** includes a 5% pullback and days at the high. Neither includes exactly 10%.

Shiller P/E compares prices with ten years of average inflation-adjusted earnings. VIX measures expected volatility. The study uses Shiller P/E with a three-month lag to reduce look-ahead. For an April session it uses January CAPE. Actual release dates and historical revisions can differ. Missing observations are never carried forward.

Each filter shows the share of eligible SPX trading days that met that rule alone. The three reference values under drawdown, VIX and Shiller P/E are the 10th, 50th and 90th percentiles across those eligible days, including days that failed the rule. Monthly readings count once per eligible trading day. These comparisons describe the available history and do not set fair value. The chart marks episodes that satisfy every enabled rule.

Consecutive qualifying sessions form one episode. Forward price returns exclude distributions. Each starts at the first qualifying SPX close and ends at the first close on or after the 1-month, 6-month, 1-year or 5-year anniversary. Maximum drawdown measures the largest decline from a peak within that period. **Exclude overlapping periods** keeps the earliest complete window, skipping later starts before it ends, independently for each horizon. Incomplete or sparse windows drop out of the statistics. Results are historical observations and can have very small samples.

Choose a holding period above the **SPX** chart. On small screens, open **Filters & presets** to edit the conditions. Each dot marks the first matching close on a logarithmic price chart. Green and red indicate gains and losses over that period. Hover to preview a match or select it to find its row in **Episodes**. The small chart beside the return shows daily closes over the holding period, with a dashed line at the starting price. Select a row to return to that point on the main chart. Use the left and right arrows to step through nearby matches. **Show all** adds excluded episodes in gray without changing the statistics.

**Earnings** shows the next 30 days of reports. Select a date to see reports from that day onward, or search by ticker or company across the full period. The S&P 500 and Nasdaq-100 filters also apply to search. Reports are grouped by day and sorted by market cap, largest first. Unknown market caps sort last. Each row shows expected earnings per share, the options-implied move in either direction, trading session, and date status. A dash means data is unavailable, including when an implied move belongs to a different report date. Select a company to open its TradingView chart.

**Options** starts with a cash-secured put on QQQ. Enter a U.S. stock or ETF symbol such as AAPL, SPY or BRK.B, then choose a strategy, expiration and strike. The monitor uses standard USD contracts for 100 shares. It shows VXN for QQQ and VIX for SPY.

- **Cash-secured put** models selling one put with cash reserved to buy 100 shares at the strike. It shows the gross credit, cash required and break-even price.
- **Covered call** models owning 100 shares and selling one call. The cost basis defaults to the displayed share price. Enter your own cost per share or select **Use spot** to follow the share price again. Custom costs stay in memory by ticker until you leave Options or reload. The chart includes the shares and the call premium. Gains stop increasing at the strike. If the share cost exceeds the strike plus the premium, even the best outcome is a loss and there is no break-even price. [Covered call mechanics](https://www.optionseducation.org/strategies/all-strategies/covered-call-buy-write)

The initial selection favors a two-sided quote near 5% below spot for puts or 5% above spot for calls. The interactive chart shows profit or loss at expiration for one contract, excluding commissions, taxes, dividends, interest and early assignment. Bid and midpoint are fill assumptions. Historical last trades are labeled as scenarios.

The browser remembers the last ticker with available contracts and one pinned contract per ticker and strategy. Quotes load on demand for the selected strategy. Yahoo Finance via yfinance is available without a key. Some chains have historical trades only.

**Crypto** opens the BTC/USD chart. Select a drawdown or the sentiment score to switch charts.

- **50D SMA** and **200D SMA** independently toggle simple moving averages of consecutive daily UTC closes. The current day uses the provisional price. Each candle shows the averages as of its last day, even on a weekly or monthly chart. Changing the visible range keeps the full lookback.
- **4Y cycle** opens the full Bitcoin price history with [historical halving dates](https://bitcoin.org/en/halving) marked in UTC. Year 1 begins on a halving date, and each anniversary starts another year until the next recorded halving. The chart only marks past events. Toggle **Log scale** to switch between proportional and absolute price changes. Turning off the cycle restores the previous range. The browser remembers the overlay switches.
- **Bitcoin · BTC/USD** uses [Kraken](https://docs.kraken.com/api-reference/market-data/get-ohlc-data) for the latest price and recent candles. The 24-hour change compares that price with the nearest five-minute boundary a day earlier. Days start at midnight UTC and the current candle is provisional. [Yahoo Finance](https://finance.yahoo.com/quote/BTC-USD/history/) fills in older daily prices back to September 17, 2014. Prices can differ across exchanges.
- **Bitcoin drawdowns** compare the current price or a historical close with the highest intraday price over 52 weeks or all available history through that day. Select either figure to see the peak price and date. A gap in daily highs disables the affected comparison.
- **Crypto Fear & Greed** uses the daily 0–100 score and rating from [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/). Its chart compares each day with 1, 7 and 30 days earlier. Delayed scores show the observation date and disappear after two days.

### Local portfolio backtest

Open [Backtest](http://127.0.0.1:8765/?view=backtest) locally to test one portfolio or compare up to three. The editable example compares BRK.B with a 60% VTI / 40% BND portfolio. On a phone, choose **Edit portfolios** to see the inputs. Enter up to ten distinct US-listed USD stocks or ETFs per portfolio and assign positive weights that total 100%. **Equal weight** distributes whole hundredths of a percent. **Run backtest** applies edits, and the browser saves the last successful setup. Switching tabs preserves the draft and the previous result separately.

The date shortcuts count back from the selected end date and run the comparison. **Max** starts with the earliest shared close. All series use the same trading dates, initial investment and monthly deposits. The local API requests Yahoo Finance adjusted closes for the selected tickers only. It excludes unfinished sessions and never substitutes unadjusted prices. Material coverage gaps are flagged. Missing prices shorten or interrupt the shared calendar.

Use the copy icon to duplicate a portfolio and compare entry strategies with identical holdings. Set a **Cash reserve** percentage for each portfolio. The holding weights divide the remainder.

| Entry strategy | Purchases from the initial investment after setting aside cash |
| --- | --- |
| Lump sum | Invest at the first shared close. |
| DCA | Split purchases over 2–120 months, starting at the first shared close and continuing on the first shared close of each following month. |
| Buy the dip | Allocate the full budget to one to ten increasing drops. Each tier buys once, at the next shared close after its threshold is reached. |
| Hybrid | Reserve the specified dollar amounts for dips and spread the remainder across the selected months. |

Dip orders use a separate index of the portfolio's adjusted closes with the specified target weights applied to each day's returns. Its high includes all available shared history of those holdings before the test. A dip already in progress can trigger an order at the second shared close. Enter drops as positive percentages. The suggested 5%, 15% and 25% tiers split the dip budget 20%, 30% and 50%. Hybrid initially sets aside 20% of investable capital for dips. Editing purchase amounts keeps them fixed through later budget changes.

Unfilled orders stay in cash. **Cash** charts all idle funds and **Entry activity** lists fills, pending principal, interest and ending cash. Expand a row for trade dates and unfilled tiers. Cash compounds using the historical [three-month Treasury yield](https://fred.stlouisfed.org/series/DGS3MO) prorated like the Sharpe calculation below. Fills include interest earned on the order. Uncovered intervals earn zero interest and trigger a warning if cash was held.

New monthly deposits are separate from entry orders. On each following month's first shared close the reserve receives its target share and the balance buys fractional shares. Rebalancing restores holding weights on the first shared close of each new month, quarter or year. Pending cash stays separate until all orders have filled, after which rebalancing also resets the reserve to its target percentage. The reserve can drift between resets. **Never** leaves existing holdings untouched. Adjusted prices reflect splits and reinvested distributions. Taxes, fees and slippage are excluded.

Balances include deposits. Returns, CAGR and drawdowns use [time-weighted](https://www.gipsstandards.org/standards/gips-standards-for-fiduciary-management-providers/gips-standards-handbook-for-fiduciary-management-providers/) daily returns that exclude deposits. CAGR requires at least one year between actual closing dates. **Annual returns** appears alongside Balance and Drawdown. It shows up to 12 years per page, newest first, and marks partial calendar years.

**Recovery time** counts calendar days from the first low of the maximum drawdown to the first close that regained the prior peak. New deposits cannot end a drawdown. A portfolio with no drawdown shows zero days. An open recovery at the end of the test shows **Unrecovered**.

**Sharpe ratio** uses the [mean daily excess return divided by its sample standard deviation](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm), annualized by multiplying by the square root of 252. The risk-free proxy is the [three-month US Treasury yield](https://fred.stlouisfed.org/series/DGS3MO) observed on or before the starting close of each interval. Vane prorates the annual yield by elapsed calendar days using [365 or 366 days per year](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/interest-rates-frequently-asked-questions). A dash indicates insufficient coverage, fewer than two returns or effectively zero dispersion. Treasury observations older than seven days and gaps between portfolio closes over seven days leave the ratio unavailable. Neither condition changes the simulation period.

Results describe the chosen holdings, with no reconstruction of former index members or historical screener picks.

### Local stock screener

Open [Screener](http://127.0.0.1:8765/?view=screener) to search the combined S&P 500 and Nasdaq-100. Each ticker appears once. Select a row for price and valuation history, peer comparisons, annual results and the points behind both scores. **Open in Options** loads that symbol's put chain.

**Price + P/E** marks up to four fiscal year-end multiples on the price chart. Select a multiple to see the closing price and date. A non-trading year-end uses the preceding close within four calendar days. The **TTM** marker appears only when the chart includes the latest quote date. **Price** hides these markers and **P/E** compares the readings as bars.

| Screen | What it shows | Default order |
| --- | --- | --- |
| Compounders | Businesses that pass every long-term check below | Highest median ROIC |
| On Sale | Compounders with an unusually low valuation, a drawdown and no review flags | Deepest 52-week drop |
| Deep Value | The previous Quality Value screen | Highest Value score |
| Custom | All constituents, with editable filters | Largest market cap |
| Watchlist | Companies you starred, regardless of qualification | On sale, then Review |

Select the star in a row or company panel to save or remove that ticker. Watchlist search includes the entire scan. Clear the search to return to saved stocks. The list is private to this browser profile and site address, stored under `vane.watchlist.v1`. A refresh recalculates its status. If a ticker leaves the scan, it remains removable. No background notifications are sent.

#### Compounders and On Sale

The ten-year screen needs eleven consecutive annual statements spanning ten growth intervals. Select a company to inspect the individual checks and expand its last ten annual results. A dash indicates unavailable data. The rated count includes only companies with a reading for every Compounder check. Companies without enough data remain searchable in Custom and Watchlist. The operating model covers payment processors, including Mastercard. It skips other Financials and Real Estate.

- Sales grew in at least eight intervals. Free cash flow (FCF) was positive in all ten recent years. Split-adjusted FCF per share grew in at least seven intervals and compounded at least 5% per year.
- Median after-tax operating income divided by average invested capital exceeds 15%, with at least seven usable years. For the long-term filing data, invested capital is approximated by equity plus debt.
- The median operating margin over the last three years is at most two percentage points below the first three of the ten years. Latest net debt / EBITDA is at most 2×. Share count grew at most 1% per year.

**On Sale** requires a Compounder at least 15% below its 52-week high and either a trailing P/E at or below its 25th percentile or an annual FCF yield at or above its 75th percentile. Both percentiles use seven to ten paired fiscal year-end observations, with half weight on ties. Each uses the last close within four calendar days of the fiscal year-end and split-adjusted reported shares. Annual average shares are a fallback. Only years with positive earnings and available cash flow enter the comparison. The metrics describe the company's history and should not be used as point-in-time trading signals.

**Review** excludes a stock from On Sale while preserving its long-term qualification. In addition to the annual warnings below, flags cover two successive sales slowdowns totaling at least five percentage points, a two-year median ROIC at least five points below the prior three years, FCF per share down at least 10%, and P/E at or below half its historical median. A sharp change in valuation calls for investigation. These checks cannot identify the cause or measure competitive threats such as AI.

On Sale also requires quarterly sales and operating margins comparable year over year, with the latest period ending within 155 days. Flags include contracting sales, sales growth at least five points below the year-earlier growth rate (or the three-year trend when unavailable), and a margin drop of at least two points.

**Sources** include a [free archive of SEC Company Facts](https://huggingface.co/datasets/DenyTranDFW/edgar_xbrl_companyfacts/tree/e4088db1b10363c29719508935991a851587d17c) through early October 2026. Vane reads the original US-GAAP 10-K and 10-Q records for matched issuers, using operating cash flow less purchases of property, plant and equipment or productive assets for FCF. It supplements newer periods with Yahoo Finance statements and uses Yahoo split events and historical prices. Cash flow and share definitions can vary between providers. Missing, incompatible or ambiguous figures limit coverage. The first scan caches the relevant slices of the archive and daily prices locally.

#### Deep Value

Deep Value requires $10 billion in market cap, four consecutive profitable fiscal years, positive latest annual free cash flow, Quality ≥ 75, Value ≥ 55, average ROIC ≥ 10% and net debt / EBITDA ≤ 2×. Changing a threshold switches to Custom. The original four-year scores remain available in the company panel.

Vane uses its own rules inspired by [Buffett on durable returns](https://www.berkshirehathaway.com/letters/2007ltr.pdf#page=5) and [Burry on cash flow and enterprise value](https://forum.valuepickr.com/uploads/short-url/a0kYbq6dyyVGBEVODr6kemhLCxH.pdf#page=2). The numbers cannot establish a competitive advantage or management quality. Scores interpolate linearly between these endpoints, cap each component at its weight and require all inputs for that score. An unrated company may still have a score on the other dimension.

| Quality factor | Points | Zero points | Full points |
| --- | ---: | ---: | ---: |
| Three-year average return on invested capital | 25 | 0% | 20% |
| Positive annual FCF observations | 20 | 0 | 4 |
| Net debt / EBITDA | 20 | 3× | 0× |
| Annualized net income growth | 15 | −5% | 10% |
| Operating margin range over four fiscal years | 10 | 12 percentage points | 2 percentage points |
| Annualized change in shares outstanding | 10 | +3% | −1% |

Four consecutive statements give three annual ROIC observations. Each divides operating income after tax by average opening and closing invested capital. Earnings and share growth need positive endpoints. Net debt subtracts cash and equivalents from total debt. EBITDA uses EBIT plus depreciation and amortization. Stale annual data over 550 days old is excluded.

**Value** awards up to 40 points for normalized FCF yield between 0% and 10%. It awards up to 30 points each for EV/EBITDA discounts to peers and to the company's historical median. A 40% premium gets zero points, parity gets 15 and a 40% discount gets 30. EV approximates market cap plus net debt and uses the latest fiscal balance sheet. Peer medians need four other distinct issuers with positive multiples, preferring industry and then sector. Historical comparisons use at least three of the last four fiscal year-end multiples from Yahoo, whose accounting conventions can differ from the live estimate.

**Cash flow scenario** uses the lower of the latest annual FCF and the three-year median. Divide by market cap for normalized yield. The separate per-share estimate capitalizes positive normalized FCF at a fixed 10% required return with flat cash flow and zero net borrowing. Margin of safety equals 1 − price / modeled value. A high relative Value score can coexist with a negative margin under this assumption. The table's FCF yield uses the latest fiscal year alone.

**Price and risks** are separate from the scores. The chart shows up to five years. Stock details compare price to the 200-day average, 52-week high and highest split-adjusted close available from Yahoo, which may predate the chart. Flags highlight declines of 20% or more in annual net income or FCF from a positive base, an operating margin drop of at least two percentage points, or net debt above 2× EBITDA. P/E stays optional.

#### Historical diagnostic

Run `python -m scripts.screen_replay <folder> --download-prices` with the supplied `statements.json` in that folder. Omit the final flag to reuse a saved `prices/` directory. The command writes `replay.csv` and `observations.csv`. The input maps symbols to annual filings prepared by `scripts.screen_replay_inputs.company_history` from [SEC Company Facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). The original run used [this free EDGAR mirror](https://huggingface.co/datasets/DenyTranDFW/edgar_xbrl_companyfacts/tree/e4088db1b10363c29719508935991a851587d17c).

The fixed 30-company sample has survivorship bias and incomplete coverage. Each June from 2015 through 2025, the replay uses earlier original filings only, sector peers within the sample and the last June close. Portfolios rebalance equally at the next session's close and hold to the following July rebalance. Total returns use adjusted closes, idle cash earns zero and costs and taxes are omitted. The replay approximates invested capital with debt plus equity, EBITDA with operating income plus D&A, and market cap with last reported shares times price. It cannot establish how the full historical index membership would have performed.

The local scan uses Wikipedia index membership, [Yahoo Finance through yfinance](https://github.com/ranaroussi/yfinance) and [Cboe options listings](https://www.cboe.com/markets/us/options/symbol-directory/equity-index-options). It needs no key. This scan runs only in the local version. Yahoo data is intended for personal use.

## Loading and refreshing

The first stock scan runs in the background and takes several minutes. The browser filters the saved results locally. Subsequent visits check for a fresh scan after 6:30 p.m. Eastern on weekdays. The optional daily refresh job also updates the screener after first use. Refresh requests regular-session quotes again and reuses annual data for up to 20 hours. If the scan fails, the previous snapshot can remain visible for up to seven days with its original date.

Market opens on SPY. It loads a small overview first and requests full history for the chart you open. The SPY and QQQ drawdown charts reuse their ETF history. On reopening the app, the browser can show the last public overview and matching SPY chart for up to 24 hours. The **Saved overview** label stays visible until the server responds successfully. The full snapshot remains available at `/api/market`.

Both crypto feeds load independently and only while the Crypto tab is open, including on weekends. The two drawdowns reuse the Bitcoin chart history. The browser checks for updates every five minutes while visible. Select **Refresh** for an earlier check. The server caches current Bitcoin quotes for up to a minute. Both feeds work without an API key.

Switching tabs reuses recent charts, the economic calendar and up to eight option chains in memory. A repeat visit within one minute skips duplicate requests. Older results stay visible during a refresh. Use **Refresh** to check again immediately. The server still applies its provider limits.

When an option request is slow, Vane checks for a matching saved chain from the same session fetched within the last 15 minutes. Saved results keep their original timestamps. If Yahoo supplies no quote time, the saved bid and ask show when Vane fetched the chain. Historical IV estimation runs only for eligible puts missing usable provider IV.

## Bid, ask and IV

**View Cboe chain** opens the selected ticker’s option chain on Cboe.

For automatic delayed bid, ask and provider IV, you can connect the **Free** API plan from Options Profit Calculator. It requires email and card verification, costs $0 and refuses requests after the free allowance. Save `OPC_API_KEY=your_key` in a file named `.env` beside this README and select **Refresh**. The server reads the key locally and shares its request allowance across tickers. [API registration](https://www.optionsprofitcalculator.com/api-signup.html) · [Free plan terms](https://docs.optionsprofitcalculator.com/pricing)

## Daily refresh on Windows

Run `scripts\install-daily-refresh.ps1` in PowerShell to register **Vane Daily Refresh** for the current Windows user. On a PC set to Eastern time, it checks QQQ puts at 9:35 a.m. and 3:55 p.m. on weekdays. At 6:30 p.m. it refreshes sectors, market indicators, both calendars, and QQQ puts. Covered calls load on demand. The task can run with the browser and web server closed while the user is signed in. It catches up after missed runs when the PC is available. The installer prints the task name and next run time. It keeps the original task name when updating an existing Disclosed installation to avoid scheduling the refresh twice. The full refresh writes `data/cache/daily-refresh.json`, and the options check writes `data/cache/options-refresh.json`.

## Run

Install the dependencies and build the interface once:

```powershell
uv sync --extra dev --extra screener
npm --prefix web ci
npm --prefix web run build
```

Then start the app with:

```powershell
uv run --extra screener vane
```

Open `http://127.0.0.1:8765` in a browser. Keep the terminal open while using the app and press `Ctrl+C` to stop it.

Prerequisites are [uv](https://docs.astral.sh/uv/), Node.js 20.19+ or 22.12+ with npm, and internet access when fetching uncached market data.

## Hosted dashboard

The [public dashboard](https://vane.k23k.dev) runs on Vercel Hobby, which serves the React build and runs the Python API on demand. The scheduled refresh uses `CRON_SECRET`. Set it in the project's Production environment. To enable the optional options feed, add its free-plan `OPC_API_KEY` there as well. Redeploy after changing environment variables.

The weekday refresh starts in the 23:00–23:59 UTC window, after the US market closes. It writes market data, earnings, and economic events to the project's private Blob store. Option chains load on demand. The hosted schedule runs independently of the Windows task. [Vercel Hobby cron timing](https://vercel.com/docs/cron-jobs/usage-and-pricing)

Pushing to `main` in [the GitHub repository](https://github.com/K23K-dev/vane) triggers a production deployment. Check the release in the [Vercel project](https://vercel.com/kevin-kous-projects/vane/deployments). The FastAPI entry point is `backend.main:app` for both local and hosted use. Vercel sets `VANE_SERVERLESS=1` for the backend and builds React with `VITE_HOSTED_RESEARCH=1`. For local development, leave both flags unset.

## Private deployment with Docker

The image serves the built interface and `/api` from one Python process on the same origin. Use one always-on Linux container with persistent storage mounted at `/data`. The service runs as UID/GID `10001` and needs write access to `/data/cache`. When using a host directory instead of a Docker volume, grant that user access before startup. [Docker volumes](https://docs.docker.com/engine/storage/volumes/)

Build and run a private copy from the project directory. If using the optional options feed, set `OPC_API_KEY` in your environment or your host's secret settings.

```powershell
docker build -t vane:local .
docker run -d --name vane --restart unless-stopped -p 127.0.0.1:8766:8765 --mount source=vane-data,target=/data -e OPC_API_KEY vane:local
```

If you already have a `disclosed-data` volume, keep that name in the mount to reuse its cache.

Open `http://127.0.0.1:8766`. For a remote host, keep access private through a VPN or an authenticated HTTPS gateway covering the entire site, including `/api`. The application has no built-in user authentication. Review each data provider's display rights before sharing market data with anyone else.

The container listens on `0.0.0.0` internally. It uses the host's `PORT` when supplied, otherwise `VANE_PORT` or port `8765`. Docker's health check calls `GET /api/health`. Query the same endpoint through your gateway to check external routing. It reports application health independently of upstream data availability.

The image enables `VANE_HOSTED=1`. Its background scheduler uses America/New_York time for the 9:35 a.m. and 3:55 p.m. weekday options checks and the 6:30 p.m. full update. It catches up after restarts. Keep the process running between requests and reuse the same volume across releases. Check the most recent data refresh results inside the container with these commands.

```powershell
docker exec vane cat /data/cache/daily-refresh.json
docker exec vane cat /data/cache/options-refresh.json
```

## Data sources

- Market indicators use Yahoo Finance ETF closes, U.S. Treasury daily par yields, [Cboe volatility histories](https://www.cboe.com/tradable_products/vix/vix_historical_data), the [New York Fed effective federal funds rate](https://www.newyorkfed.org/markets/reference-rates/effr), and Robert Shiller's monthly data via DataHub. FRED backs up yields, volatility and the effective rate. Hover over the EFFR source link to read the rate notice. See the [New York Fed terms](https://www.newyorkfed.org/privacy/termsofuse).
- Options uses Yahoo Finance and an optional Options Profit Calculator feed. Both strategies show provider IV where available. Only puts include historical trade-based IV estimates.
- The economic calendar uses [BLS](https://www.bls.gov/schedule/), [BEA](https://www.bea.gov/news/schedule), [Census Bureau](https://www.census.gov/retail/release_schedule.html), [Federal Reserve](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm), [FRED](https://fred.stlouisfed.org/releases/calendar?rid=180), and New York Fed schedules. Weekly claims dates are limited to the published schedule.
- The earnings calendar uses the [EarningsNxt calendar API](https://earningsnxt.ai/docs/api#calendar) with Yahoo Finance date checks, market caps, and date-matched EPS estimates. Estimated dates can move. Index filters use Wikipedia's [S&P 500](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) and [Nasdaq-100](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) constituent tables. [LogoAPI](https://logoapi.sh/docs) serves ticker logos directly to the browser. Missing logos fall back to ticker initials.

## Development

### Project layout

| Path | Contents |
| --- | --- |
| `web/src/features/` | One directory per tab, including its components, styles, hooks and tests |
| `web/src/charts/` | Shared price history charts, candle grouping, drawdowns and overlays |
| `web/src/components/` | Reusable controls and company logos |
| `web/src/lib/` | Shared requests, formatting, ticker normalization and tab state |
| `backend/main.py` | FastAPI entry point for the web app and API |
| `backend/` | Market feeds, options, calendars, public fund histories and refresh logic |
| `backend/screener/` | Scan assembly, SEC and Yahoo data, scoring and local routes |
| `tests/` | Python tests, with screener tests in `tests/screener/` |
| `scripts/` | Public data builds, local refresh installation and historical screen replay |
| `web/public/data/` | Public SEC sample and historical archive |
| `data/` | Fallback fund and yield observations plus a gitignored local cache |

Generated files in `data/cache/` and `web/dist/` stay out of source control. The watchlist lives in browser storage.

### Local development

After [setup](#run), run the API in one terminal:

```powershell
uv run --extra screener uvicorn backend.main:app --reload --host 127.0.0.1 --port 8765
```

Run the Vite interface in a second terminal:

```powershell
npm --prefix web run dev
```

The Vite development server proxies `/api` to `http://127.0.0.1:8765`.

## Verify

```powershell
uv run --extra dev --extra screener pytest
npm --prefix web test
npm --prefix web run build
```

## Troubleshooting

- `Port 8765 is already used`: close the other local program or the older Vane window, then relaunch.
- The interface cannot build: confirm `node --version` is 20.19+ or 22.12+ and `npm --version` works.
- The Python environment is damaged or too old: remove only the `.venv` folder inside this project, then repeat the setup commands above.

## Source limitations

- Yahoo Finance is an unofficial feed with no service-level guarantee.
