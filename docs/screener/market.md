# Price and volume calculations

The [Phase 1 implementation](phase-1.md) uses Vane's existing Yahoo Finance feed. This page documents the original feasibility assessment and formula choices.

Use one engine for the 79 shared Stock and ETF entries. The fund-specific premium to NAV additionally needs a matching fund valuation. The 58 Ready calculations in this group cover 21 market fields and 37 technicals. The 21 Limited calculations cover the two extended sessions, exact trade time, relative volume at time, VWAP and the candlestick dictionary. A pasted ETF ticker must go through the same candle validation as an equity.

## Data contract

- Use an [Alpaca Basic account](https://docs.alpaca.markets/us/docs/about-market-data-api) for the proposed personal build. A free key is required. Plan on at most 200 historical requests per minute, U.S. stocks and ETFs, and historical data from 2016 where available. The live Basic feed sees IEX only. The [market data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq) documents historical consolidated SIP requests with an end at least 15 minutes old. Validate this on the intended account. Never silently switch from SIP to IEX, particularly for turnover and volume.
- Request [bars](https://docs.alpaca.markets/us/reference/stockbars) in symbol batches. A sample query is `GET /v2/stocks/bars?symbols=AAPL,MSFT&timeframe=1Day&start=2025-01-06&end=2025-01-08&feed=sip&adjustment=split&limit=10000`. Set the key and secret via the provider's HTTP headers in the backend. Consume every `next_page_token`. The cap of 10,000 covers the page across symbols. A page with one ticker can be valid. Reconcile returned symbols to those requested.
- Store the raw observation and separate split-adjusted price and volume series. Keep the total-return basis for existing backtests and risk measures. For a close-to-close total return use a dividend-adjusted series and avoid adding dividends a second time. Rebuild affected windows after splits or changes in [corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1).
- For daily regular bars check dates against the U.S. exchange calendar and release cutoff. Reuse Vane's `backend/market/sessions.py`. Do not assume provider daily volume and a sum of regular minute bars have identical coverage. Test a liquid security, an inactive security and a half-day. Where exact regular-session isolation matters, filter eligible minute bars and document the aggregation. Never sum a daily bar and its constituents.
- For a five-minute RSI, use the last 15 or more **completed regular five-minute bars** ending before the delayed cutoff. Wilder smoothing needs an initial 14 changes and subsequent history. A 5-minute interval describes bar length, independently of a feed's latency. Start with a watchlist. At 100 symbols × 78 five-minute bars per full session, a ten-session bootstrap is 78,000 rows before missing bars. This is at least eight full or partial pages at 10,000 rows per page.
- Use America/New_York and half-open session windows. Premarket begins at 04:00 ET and ends at the exchange open. Post-market runs from the official close until the applicable extended close, typically 20:00 ET on a full day. Use the venue's holiday schedule. Filter closing-auction prints where available. Return missing rather than zero on missing coverage. [TradingView's extended-hours definitions](https://www.tradingview.com/support/solutions/43000775782-how-are-the-most-popular-filters-connected-with-pre-market-and-post-market-calculated/) inform the split.

## Calculation conventions

`O,H,L,C,V` are open, high, low, close and share volume. `C1` is the prior close. `C[n]` means n completed bars ago. The default interval is daily. A window includes the as-of bar unless explicitly marked prior. Use population standard deviation for bands, sample covariance and variance for beta, linearly increasing weights 1…n for WMA and an initial n-bar mean for exponential smoothers. Wilder's update uses alpha = 1/n. EMA uses 2/(n+1). Reuse the full stored history for recursive series. Use null for unready windows, nonfinite inputs and undefined divisions.

| Field | Decision |
| --- | --- |
| [Performance](https://www.tradingview.com/support/solutions/43000636536-how-is-performance-calculated-in-the-screener/) | Preserve Vane's adjusted 21/42/63-session close returns. Add a separate calendar performance metric using reference open and split-adjusted close. |
| [Relative volume](https://www.tradingview.com/support/solutions/43000635874-how-do-we-calculate-relative-volume-and-relative-volume-at-time/) | Ordinary relative volume compares today's volume with the ten previous bars. At-time compares a single five-minute slot against the same slot on prior days. |
| [Volatility](https://www.tradingview.com/support/solutions/43000635876-how-is-volatility-calculated-in-the-screener/) | Daily uses true range over low. Week and month use a mean of daily normalized high-low ranges. Keep close-return risk statistics separate. |
| [Pivots](https://www.tradingview.com/support/solutions/43000521824-pivot-points-standard/) | Compute on completed prior periods, except the current open used by Woodie. In R/S pairs take the plus sign for resistance and minus for support. |
| [Ratings](https://www.tradingview.com/support/solutions/43000614331-technical-ratings/) | Use the individual voting conditions in the linked specification. Compare the current bar with its predecessor for slope and crosses. Give each of the two groups half the weight. For trend-dependent oscillator votes define Vane uptrend as rising EMA13 and downtrend as falling EMA13. Record this implementation choice and test against fixtures before advertising comparability. |

A crossing above requires the previous left value to be at or below the previous right and the current left to be higher. Require both valid bars. A simple greater-than filter only checks the current pair. Give each rule its own interval, lookback and comparator. Avoid a global period that silently changes fundamental filters.

## What was checked

The unauthenticated Alpaca bar probe returned HTTP 401. That verifies the need for a key. No private key was read or requested. The following arithmetic check used a different, open [Alpha Vantage IBM demo](https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=IBM&apikey=demo). It returned 100 raw daily bars through 2026-12-28. Repeating the request later will move the window.

| Fixture | Result |
| --- | --- |
| 20-bar mean and 50-bar exponential mean | 272.071000 and 258.380970 |
| 14-bar RSI and ATR | 63.050404 and 8.302113 |
| 10-prior-bar relative volume | 0.330598 |
| 30-day performance | 14.7260% using the 2026-11-27 open |
| Vane bundled close-only archive | 45 series passed date, positivity, band ordering and RSI range checks |

Run `python docs/screener/check_prices.py --archive web/public/data/history` from the repository root. Add `--daily path/to/IBM.json` to replay an Alpha Vantage daily response saved locally. The short demo uses raw inputs and a bounded warmup, so it validates the formulas on that sample only. The archived closes cannot test volume, intraday sessions or the full market universe.
