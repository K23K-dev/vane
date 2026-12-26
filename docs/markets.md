# Market data and signals

[Open Vane](https://vane.k23k.dev) · [Backtest](research.md) · [Refresh jobs](operations.md#background-refresh)

## Market

Each indicator has its own publication schedule. Select a chart to see observation dates. Changing the visible range leaves moving average and percentile windows unchanged.

| Indicator | Calculation and source |
| --- | --- |
| SPY and QQQ moving averages | The 50-day and 200-day exponential moving averages (EMAs) start with the mean of the first 50 or 200 trading closes. Each new close gets a weight of 2 ÷ (days + 1). Grouped candles show the daily EMA on the last session in the candle. Select either EMA to hide or show it on both ETF charts. |
| SPY and QQQ drawdown | Percentage below each ETF’s all-time closing high (ATH) as of the selected day. The peak can predate the visible chart range. |
| Sector breadth | Number of the 11 sector ETFs above their own 50-session moving average. All 11 must have a close on the same day. ETF prices come from Yahoo Finance. |
| VIX and VXN | [Cboe implied volatility](https://www.cboe.com/tradable_products/vix/vix_historical_data). Changes are in index points. Percentiles compare the displayed reading with daily closes strictly before the selected day. |
| Put/call ratio | [Cboe daily statistics](https://www.cboe.com/markets/us/options/market-statistics/daily) report total put volume divided by total call volume across products on Cboe. A reading of 0.80 means about 80 puts traded per 100 calls. The dashed line at 1.00 marks equal volumes. The change is the difference from the previous trading session, shown only when both reports are available. |
| Shiller P/E | Monthly readings from Robert Shiller via DataHub. Percentiles use the preceding 10 years, 30 years and all available history. |
| Margin debt | [FINRA customer balances](https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics) since January 1997. The growth gap subtracts SPY annual price growth from debt growth in percentage points. The percentile compares the last 120 annual readings. FINRA reports with a lag. |
| CNN Fear & Greed | Daily score and rating from a [community archive](https://github.com/whit3rabbit/fear-greed-data) starting February 1, 2021. Vane hides readings older than seven days. |
| CTA model | A daily estimate of S&P 500 trend exposure, from −100 short to +100 long. The [CFTC groups CTAs with other leveraged funds](https://www.cftc.gov/sites/default/files/idc/groups/public/%40commitmentsoftraders/documents/file/tfmexplanatorynotes.pdf). The model uses SPX closes only. |

The overview loads first. Charts load their full histories on demand. The browser can reuse the overview and matching daily histories for up to 24 hours. The fixed 1986–89 VXO archive can be reused for 30 days. A dash or gap indicates insufficient data.

The put/call chart opens on **5Y**. It shows daily readings for **1M, 3M and 1Y**, weekly averages for **2Y and 5Y**, and monthly averages for **10Y, 30Y and All**. Each reported trading day in the visible range counts equally, including days in partial weeks and months. Weeks start on Monday. On averaged charts, the latest daily ratio and change stay visible while you hover or use the arrow keys to inspect each average and its dates.

The daily archive starts on September 27, 1995. Vane bundles the [Cboe historical series](https://www.cboe.com/us/options/market_statistics/historical_data/) and appends new completed sessions from Cboe’s daily reports. Four dates are absent from Cboe’s early archive (December 16, 1996, June 11, 1998, October 18, 2000 and March 28, 2002). Vane leaves these observations out.

The archive uses the total volume ratio from `pcratioarchive.csv`, then `totalpcarchive.csv`, then `totalpc.csv` through October 4, 2019. Later files take precedence where their dates overlap. From [October 7, 2019](https://cdn.cboe.com/data/us/options/market_statistics/daily/2019-10-07_daily_options) onward, the source is the **TOTAL PUT/CALL RATIO** row in each session’s report. A refresh requests at most four missing reports after the bundled dates. If a report is late, the row shows the date of the last available reading for up to seven days. [Hedging and other trading activity](https://www.cboe.com/insights/posts/how-early-exercise-order-flow-impacts-equity-option-put-call-ratios) can affect the ratio, so it cannot establish market direction or fair value on its own.

If a Signals refresh fails, Vane keeps the previous chart and results together while the filters are unchanged. Select **Refresh** to try again.

With [local Tiingo](operations.md#local-intraday-prices) or [the hosted feed](operations.md#hosted-intraday-prices), SPY, QQQ, VIX and VXN open on **1D** once bars are available. Times show the end of each completed five-minute interval during regular U.S. stock trading hours. The sector grid uses intraday returns only for **1D** and only when all 11 quotes are current.

The indicator table and **1D** chart use the same previous trading session's close, even after the official daily close arrives. If daily history skips that session, Vane uses the previous close supplied with the intraday bars. For a settled sector with a missing baseline, the grid can use the closing return from a complete batch of all 11 sector quotes. A dash means Vane could not verify the return.

[Yahoo Finance delays Cboe indices by 15 minutes](https://help.yahoo.com/kb/finance/article-exchanges-data-delays-sln2310.html). VIX and VXN can appear further behind while the next candle completes or the dashboard waits to refresh. Dip signals still compare SPX and VIX closes from the same date.

Longer ETF charts, EMAs and drawdowns include the latest provisional session until the daily close arrives. The **1D** change beside the current price compares it with the previous close, even on a monthly candle. Prior candles show their own open-to-close move. Signals, Cycles, backtests and saved daily histories stay on completed sessions.

### CTA positioning

The score describes a hypothetical trend follower. It cannot tell you how much money funds hold or will trade. Changes are in score points since the prior close.

1. Calculate 63, 126 and 252-session SPX log returns. The chart shows the corresponding 3M, 6M and 12M simple returns.
2. Divide each log return by the root mean square of the past 63 daily log returns times the square root of its horizon. Clip each result to −1 through +1. For zero volatility, use the sign of the return.
3. Compare the 20-session and 120-session simple moving averages. The crossover contributes +1 when the shorter average is higher, −1 when lower and zero on a tie.
4. Give each of the four signals 25% weight and multiply the result by 100. When annualized volatility exceeds 15%, scale the score by 15% divided by that volatility. Annualization assumes 252 sessions.

CTA history starts in January 2000. Each score uses the 253 SPX closes ending on that day, including 1999 closes where needed. Changing the chart period only changes the visible dates.

## Macro

[U.S. macro](http://127.0.0.1:8765/?view=macro) uses [FRED](https://fred.stlouisfed.org/) data. Select a reading to chart it. Hover over the chart or use the arrow keys to see other indicators for the same month. CPI and interest rates have optional comparison lines. Real GDP follows the last completed quarter. The dates refer to the periods measured. Releases come later and can be revised.

- CPI, core CPI, M2 growth, real GDP and industrial output compare with the same period a year earlier. A missing comparison leaves a gap. Payrolls show the monthly change in nonfarm jobs.
- Fed funds and Treasury yields are monthly averages. The yield curve shows the 10-year yield minus the 2-year yield in percentage points. Daily rates remain available through the market API, including the [New York Fed effective federal funds rate](https://www.newyorkfed.org/markets/reference-rates/effr) under the [New York Fed terms](https://www.newyorkfed.org/privacy/termsofuse).
- The [Sahm rule](https://fred.stlouisfed.org/series/SAHMCURRENT) compares the three-month average unemployment rate with its low over the previous year. The dashed line marks 0.50 percentage points. [Recession shading](https://fred.stlouisfed.org/series/USREC) uses dates identified after the fact.

Vane caches macro data for 15 minutes on Vercel and six hours locally. If a refresh fails, it can serve the last verified data for up to seven days with a warning.

## Market cycles

[Cycles](http://127.0.0.1:8765/?view=cycles) compares the current SPX pattern with earlier SPX periods. Returns exclude dividends.

### Fractals

Fractal searches use the last 30 years of data. The entire pattern, including the starting close, must fit within that period.

Vane checks every eligible trading day, regardless of the month or day of the year. Each window spans 63, 126 or 252 trading sessions. When patterns overlap, Vane keeps the higher-ranked match. Select one of the five closest matches to compare it with the current market.

Each path starts at the close just before its first session. Vane expresses each daily open, high, low and close as a percentage change from that starting price. The gap is the root mean square difference between corresponding prices, in percentage points. A smaller gap means a closer pattern. Only complete candle windows qualify. If the current window lacks candles, Vane switches the entire search to closes and labels it.

**Price + rates** puts matches with the same interest rate trend first, then sorts each group by price gap. The trend compares the previous completed month's average effective fed funds rate with six months earlier. A rise or fall of at least 25 basis points counts as rising or falling. Smaller changes count as steady. The rate is a historical proxy for policy direction. **Price only** ignores the rate trend and is the fallback if the current comparison lacks data.

The two candlestick charts share a scale. Switch to lines to overlay the closes. The shaded area shows the next 42, 63 or 126 trading sessions for the 3M, 6M or 1Y window, respectively. Returns start at the historical match close. Vane stops the chart and hides any returns that would reach the current window. Later outcomes never affect the ranking.

## Calendar

[Calendar](http://127.0.0.1:8765/?view=calendar) groups earnings and economic releases by date. Search for a company, ticker or release, or choose **Earnings** to filter by index and **Economic** to filter by report. Mint dots mark earnings and amber dots mark releases.

### Economic calendar

The schedule covers up to six months of inflation, jobs, retail sales, GDP, PCE and FOMC releases. Times are Eastern. **Time TBD** means the publisher supplied a date without a time.

The calendar combines [BLS](https://www.bls.gov/schedule/), [BEA](https://www.bea.gov/news/schedule), [Census Bureau](https://www.census.gov/retail/release_schedule.html), [Federal Reserve](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm), [FRED](https://fred.stlouisfed.org/releases/calendar?rid=180) and New York Fed schedules. Weekly claims dates follow the published schedule.

When a source fails, Vane retains verified future dates for that report. The hosted calendar also checks a weekly backup of the [CPI](https://www.bls.gov/schedule/news_release/cpi.htm), [employment](https://www.bls.gov/schedule/news_release/empsit.htm) and [producer price](https://www.bls.gov/schedule/news_release/ppi.htm) tables during its scheduled refresh. A [bundled copy](../data/bls-calendar.json) fills gaps in older snapshots. The API records when a backup was verified and flags backups older than eight days.

### Earnings

The next 30 days of reports come from [EarningsNxt](https://earningsnxt.ai/docs/api#calendar). Yahoo Finance supplies date checks, market caps and date-matched EPS estimates. Dates can change. An implied move for a different report date stays blank.

Index filters use the [S&P 500](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) and [Nasdaq-100](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) constituent tables. Names sort by market cap within each day. [LogoAPI](https://logoapi.sh/docs) serves logos directly to the browser.

## Signals

[Signals](http://127.0.0.1:8765/?view=signals) compares past SPX sessions that met all enabled conditions. Consecutive matching sessions form a single episode. **Show all** adds excluded episodes to the chart without changing the statistics.

- **Drawdown** uses the highest SPX close from the start of the archive through each session, even when other filters shorten the study. Thresholds are strict. A 10% drop does not meet an “over 10%” rule. The 5%, 10% and 15% presets correspond to Small, Regular and Larger adds. The Market overview shows the deepest active level.
- **Volatility** uses [VXO](https://fred.stlouisfed.org/series/VXOCLS) as a proxy for 1986–89 and [VIX](https://www.cboe.com/tradable_products/vix/vix_historical_data) from 1990. VXO tracks S&P 100 options. If VXO is unavailable the chart flags the shorter study. Combined presets require matching sessions and VIX above 25 for a 10% dip or above 30 for a 15% dip.

Each filter reports the percentage of eligible days passing that rule alone. The reference percentiles (10th, 50th and 90th) use all eligible trading days.

The chart shows one-year outcomes. The table compares 1, 3, 5 and 10 years. Each return starts at the first qualifying SPX close and ends at the first close on or after the anniversary. Returns exclude dividends. **Median CAGR** is the median of the compound annual growth rates calculated separately for each sample using the actual entry and exit dates. Maximum drawdown measures the worst peak-to-trough decline during that sample.

**Exclude overlapping periods** keeps the earliest complete window for each horizon and skips any starts before it ends. Incomplete or sparse periods drop out, so longer periods can have fewer samples.

[SPX price history](https://finance.yahoo.com/quote/%5EGSPC/history/) begins January 3, 1928. [S&P Dow Jones Indices](https://www.spglobal.com/spdji/en/indices/equity/sp-500/) reconstructed prices before the index launched in March 1957. Coverage checks account for the [1933 bank holiday](https://economics.yale.edu/sites/default/files/2023-11/Signals%26Stigmas.pdf#page=14) and [1968 four-day trading weeks](https://s3.amazonaws.com/armstrongeconomics-wp/2013/07/NYSE-Closings.pdf#page=12).

## Technicals

Vane scans up to five years of adjusted U.S. stock and ETF prices from Yahoo Finance. The daily candle becomes eligible 15 minutes after the close, including on short trading days.

| Chart range | Pattern interval |
| --- | --- |
| 3M, 6M, 1Y | Daily, last 63, 126 or 252 sessions |
| 3Y, 5Y | Weekly |

The chart can show a week in progress. The scanner waits for its final trading session. Older bars provide context for pivots and averages. Each setup must fit inside the selected range. The list separates developing setups from the latest five completed results for the selected filter. Selecting a setup highlights it in place. Use **Zoom to setup** for a closer look and **Full range** to restore the original view.

- **Support and resistance** connect at least two swing lows or highs. A swing needs three candles on either side. Dots mark touches and dashes extend the line to the latest candle. The scanner skips stale or broken lines.
- **[Bull and bear flags](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/flag-pennant)** require a rise or fall of at least 7% over 4–15 bars, followed by four quiet bars retracing 8–40% of that move. A flag expires if its range grows beyond 65% of the pole before the deciding bar.
- **[Cup and handle](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/cup-with-handle)** requires a prior advance of at least 10%, a rounded 30–160-bar base with 8–40% depth, and at least five bars of shallow pullback.
- **[Double tops and bottoms](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/double-top-reversal)** need a prior move of at least 5%, two turns within 3% of each other and an intervening pullback or bounce of at least 4%. The intervening extreme sets the neckline.
- **[Head and shoulders](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/head-and-shoulders-top)** and its inverse use five turns. LS, H and RS mark the left shoulder, head and right shoulder. The two intervening turns define the neckline. The scanner checks the size of the head and shoulders against recent trading ranges.
- **[Wedges](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/rising-wedge) and [triangles](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/symmetrical-triangle)** use at least two independent touches per boundary across 15–126 bars. The gap between boundaries must shrink by at least 25%. Both boundaries slope in the same direction for a wedge. Ascending and descending triangles have one nearly flat boundary. Symmetrical triangles have falling highs and rising lows.

The chart opens on a developing setup when one qualifies. **Early** applies to flags and handles after two qualifying bars. **Forming** means the shape has met its rules. Reversals, wedges and triangles wait three bars to confirm the last turn and skip shapes that already broke during that wait.

The first subsequent close beyond a boundary decides the outcome. Triangles can break either way. Rising wedges need a close below the lower boundary and falling wedges need a close above the upper one. A break in the opposite direction counts as a failure for a wedge. Select a level below the chart to see its value at the decision date or the latest close for a developing setup.

Unresolved shapes expire and overlapping setups can be missed. A tentative label marks ambiguous geometry.

**Setup quality** compares volume with the median of 20 earlier usable bars and price with the prior 50-bar average. Weekly volume uses average full-day activity. Missing volume stays unknown. A setup shows contraction when recent median volume falls below 80% of the preceding baseline.

**Strong breakout** requires a clear fit, at least 1.5× normal volume and a close at least 0.25 times the previous 14 bars’ average true range past the boundary. Ambiguous or shallow breaks grade weak. Other breaks grade mixed. Grades describe conditions at the close and do not estimate future returns.

**Follow-through** uses the original breakout level. A close back at or through it in the next five bars marks a failed break. If all five closes hold, a wick within 0.1 average true range of the level or through it counts as a held retest. Later candles never change the original grade.

## Options

Options, Technicals and local Backtest share a [searchable directory](operations.md#refresh-ticker-suggestions). Try `REMX` or `rare earth` and select the fund with a click or the arrow keys and Enter. When a company has multiple share classes, choose the one you want. You can still type a valid ticker outside the list. Some listed stocks and ETFs have no options data.

Each scenario covers one standard 100-share USD contract at expiration. A cash-secured put reserves enough cash to buy 100 shares at the strike. A [covered call](https://www.optionseducation.org/strategies/all-strategies/covered-call-buy-write) includes the shares and caps gains at the strike. Cost above the strike plus premium leaves no break-even price.

Bid and midpoint fills are assumptions. Quotes can be delayed or unavailable. Scenarios exclude commissions, taxes, dividends, interest and early assignment. Vane uses Yahoo Finance and an [optional delayed feed](operations.md#local-development). Only puts can use historical trade-based implied volatility estimates.

The browser remembers the last ticker and pinned contracts. An active tab can reuse up to eight option chains. A slow request may fall back to a matching chain from the same session fetched within 15 minutes. Saved quotes retain their timestamps.

## Bitcoin

Select **Crypto** in [Market overview](http://127.0.0.1:8765/?asset=btc) to chart Bitcoin, its drawdown from the all-time high or Crypto Fear & Greed. Select **Stocks** to return to the previous stock indicator.

[Kraken](https://docs.kraken.com/api-reference/market-data/get-ohlc-data) supplies recent BTC/USD prices. [Yahoo Finance](https://finance.yahoo.com/quote/BTC-USD/history/) fills older daily prices back to September 17, 2014. Exchange prices can differ. The 24-hour comparison uses the nearest five-minute boundary one day earlier. Trading days begin at midnight UTC, and the current candle is provisional.

- Moving averages use 50 or 200 consecutive daily closes. Weekly and monthly candles show the reading on their last day.
- Bitcoin drawdown compares the selected close or latest price with the highest intraday price recorded from September 17, 2014 through that day. A gap in daily highs makes the drawdown unavailable. **Refresh** retries the history when drawdown is selected. If the live quote is missing, the price chart labels the last completed close with its UTC date.
- The cycle overlay starts each year on the anniversary of a [recorded halving](https://bitcoin.org/en/halving) until the next halving.
- [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/) supplies the daily Crypto Fear & Greed score. Readings expire after two days. The two crypto feeds refresh independently while Crypto is selected and the page is visible.
