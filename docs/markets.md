# Market data and signals

[Open Vane](https://vane.k23k.dev) · [Backtest](research.md) · [Refresh jobs](operations.md#background-refresh)

## Market

Each indicator has its own publication schedule. Select a chart to see observation dates. Changing the visible range leaves the calculation windows unchanged.

| Indicator | Calculation and source |
| --- | --- |
| SPY and QQQ moving averages | The 50-day and 200-day exponential moving averages (EMAs) start with the mean of the first 50 or 200 trading closes. Each new close gets a weight of 2 ÷ (days + 1). Grouped candles show the daily EMA on the last session in the candle. Select either EMA to hide or show it on both ETF charts. |
| SPY and QQQ drawdown | Percentage below each ETF’s all-time closing high (ATH) as of the selected day. The peak can predate the visible chart range. |
| Sector breadth | Number of the 11 sector ETFs above their own 50-session moving average. All 11 must have a close on the same day. ETF prices come from Yahoo Finance. |
| VIX and VXN | [Cboe implied volatility](https://www.cboe.com/tradable_products/vix/vix_historical_data). Percentiles show the share of earlier closes below the selected close over one year, five years and all available history. |
| Rates | U.S. Treasury 10-year par yield, the 10-year minus 2-year spread and the [New York Fed effective federal funds rate](https://www.newyorkfed.org/markets/reference-rates/effr). See [New York Fed terms](https://www.newyorkfed.org/privacy/termsofuse). FRED backs up rates and volatility. |
| Shiller P/E | Monthly readings from Robert Shiller via DataHub. Percentiles use the preceding 10 years, 30 years and all available history. |
| Forward P/E | [History of Market (historyofmarket.com)](https://historyofmarket.com/sp500/forward-pe/) supplies two distinct series. The daily estimate blends two fiscal years of forecasts using ETF weights. Vane saves weekday estimates from August 2026 onward under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). For earlier dates the chart reads 12-month consensus directly from the publisher for [display only](https://historyofmarket.com/license/). This history starts in 1990 and stays out of Vane’s API, snapshots and storage. |
| Margin debt | [FINRA customer balances](https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics) since January 1997. The growth gap subtracts SPY annual price growth from debt growth in percentage points. The percentile compares the last 120 annual readings. FINRA reports with a lag. |
| CNN Fear & Greed | Daily score and rating from a [community archive](https://github.com/whit3rabbit/fear-greed-data) starting February 1, 2021. Vane hides readings older than seven days. |

The overview loads first. Charts load their full histories on demand. The browser can reuse the overview and matching daily histories for up to 24 hours. The fixed 1986–89 VXO archive can be reused for 30 days. A dash or gap indicates insufficient data.

If a Signals refresh fails, Vane keeps the previous chart and results together while the filters are unchanged. Select **Refresh** to try again.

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
- **Shiller P/E** uses a three-month lag. April sessions use January readings. Revisions and release timing can still affect the result. Missing observations stay missing.

Each filter reports the percentage of eligible days passing that rule alone. The reference percentiles (10th, 50th and 90th) use all eligible trading days. A monthly value counts once per eligible day.

The chart shows one-year outcomes. The table compares 1, 3, 5 and 10 years. Each return starts at the first qualifying SPX close and ends at the first close on or after the anniversary. Returns exclude dividends. **Median CAGR** is the median of the compound annual growth rates calculated separately for each sample using the actual entry and exit dates. Maximum drawdown measures the worst peak-to-trough decline during that sample.

**Exclude overlapping periods** keeps the earliest complete window for each horizon and skips any starts before it ends. Incomplete or sparse periods drop out, so longer periods can have fewer samples.

[SPX price history](https://finance.yahoo.com/quote/%5EGSPC/history/) begins January 3, 1928. [S&P Dow Jones Indices](https://www.spglobal.com/spdji/en/indices/equity/sp-500/) reconstructed prices before the index launched in March 1957. Coverage checks account for the [1933 bank holiday](https://economics.yale.edu/sites/default/files/2023-11/Signals%26Stigmas.pdf#page=14) and [1968 four-day trading weeks](https://s3.amazonaws.com/armstrongeconomics-wp/2013/07/NYSE-Closings.pdf#page=12).

## Options

Type a ticker or company name and choose a suggestion with a click or the arrow keys and Enter. Suggestions come from a local list. You can still submit a ticker that isn’t listed.

Each scenario covers one standard 100-share USD contract at expiration. A cash-secured put reserves enough cash to buy 100 shares at the strike. A [covered call](https://www.optionseducation.org/strategies/all-strategies/covered-call-buy-write) includes the shares and caps gains at the strike. Cost above the strike plus premium leaves no break-even price.

Bid and midpoint fills are assumptions. Quotes can be delayed or unavailable. Scenarios exclude commissions, taxes, dividends, interest and early assignment. Vane uses Yahoo Finance and an [optional delayed feed](operations.md#local-development). Only puts can use historical trade-based implied volatility estimates.

The browser remembers the last ticker and pinned contracts. An active tab can reuse up to eight option chains. A slow request may fall back to a matching chain from the same session fetched within 15 minutes. Saved quotes retain their timestamps.

## Bitcoin

Select **Crypto** in [Market overview](http://127.0.0.1:8765/?asset=btc) to chart Bitcoin, its drawdown from the all-time high or Crypto Fear & Greed. Select **Stocks** to return to the previous stock indicator.

[Kraken](https://docs.kraken.com/api-reference/market-data/get-ohlc-data) supplies recent BTC/USD prices. [Yahoo Finance](https://finance.yahoo.com/quote/BTC-USD/history/) fills older daily prices back to September 17, 2014. Exchange prices can differ. The 24-hour comparison uses the nearest five-minute boundary one day earlier. Trading days begin at midnight UTC, and the current candle is provisional.

- Moving averages use 50 or 200 consecutive daily closes. Weekly and monthly candles show the reading on their last day.
- Bitcoin drawdown compares the selected close or latest price with the highest intraday price recorded from September 17, 2014 through that day. A gap in daily highs makes the drawdown unavailable.
- The cycle overlay starts each year on the anniversary of a [recorded halving](https://bitcoin.org/en/halving) until the next halving.
- [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/) supplies the daily Crypto Fear & Greed score. Readings expire after two days. The two crypto feeds refresh independently while Crypto is selected and the page is visible.
