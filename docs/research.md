# Screener and backtest

[Public screener](https://vane.k23k.dev/?view=screener) · [Public backtest](https://vane.k23k.dev/?view=backtest) · [Run locally](../README.md#run-locally)

## Public screener

Vane checks a fixed sample of up to 497 issuers against [SEC filings](https://www.sec.gov/about/webmaster-frequently-asked-questions). Select a company for its annual results and links to the original 10-Ks. The cutoff in the header identifies the snapshot. The sample does not track current index membership or market prices. Stars save a watchlist to this browser profile.

The browser loads the [weekly snapshot](https://k23k-dev.github.io/vane/sec-fundamentals.json) and falls back to the bundled October 4, 2026 file if needed. The original sample used [archived Company Facts](https://huggingface.co/datasets/DenyTranDFW/edgar_xbrl_companyfacts/tree/e4088db1b10363c29719508935991a851587d17c) and [SEC submissions](https://huggingface.co/datasets/syncster-data/economic-data/blob/10990903244941e14a354db9882057f32968a2a7/sec/README.md). See [refresh and publication checks](operations.md#github-actions).

## Quality score

The public score uses the first five rows, scales 90 possible points to 100 and requires all five inputs. It excludes Financials and Real Estate. The local score adds the sixth row using split-adjusted shares. Each factor interpolates between its endpoints and stays within its assigned weight.

| Quality factor | Points | Zero points | Full points |
| --- | ---: | ---: | ---: |
| Three-year average return on invested capital | 25 | 0% | 20% |
| Positive annual FCF observations | 20 | 0 | 4 |
| Net debt / EBITDA | 20 | 3× | 0× |
| Annualized net income growth | 15 | −5% | 10% |
| Operating margin range over four fiscal years | 10 | 12 percentage points | 2 percentage points |
| Annualized change in shares outstanding | 10 | +3% | −1% |

Four consecutive fiscal years provide three observations of return on invested capital (ROIC). Each divides after-tax operating income by average opening and closing invested capital. Free cash flow (FCF) is operating cash flow less purchases of property, plant and equipment or productive assets. Net debt subtracts cash and equivalents from debt. EBITDA adds depreciation and amortization to EBIT. Missing or ambiguous figures can leave scores blank.

## Local screener

The [local scan](http://127.0.0.1:8765/?view=screener) combines S&P 500 and Nasdaq-100 constituents. It uses SEC reports, Wikipedia membership, [Yahoo Finance via yfinance](https://github.com/ranaroussi/yfinance) and [Cboe option listings](https://www.cboe.com/markets/us/options/symbol-directory/equity-index-options). Yahoo supplements newer financial statements, historical prices and splits. Accounting definitions can differ across providers.

The initial scan runs in the background. After first use the app checks for an update after 6:30 p.m. Eastern on weekdays. A failed scan can leave the previous result visible with its original date for up to seven days. **Custom** searches all constituents. **Watchlist** keeps starred tickers, including ones that no longer qualify.

### Compounders

Eleven consecutive annual statements provide ten growth intervals. The screen skips Real Estate and most Financials, with an exception for payment processors. A company must meet all of these tests.

- Sales grew in at least eight intervals. FCF was positive in all ten recent years. Split-adjusted FCF per share grew in at least seven intervals and compounded at 5% or more.
- Median ROIC exceeded 15% across at least seven usable years. Long-term invested capital uses equity plus debt.
- Median operating margin over the final three years fell no more than two percentage points from the first three. Net debt / EBITDA is at most 2× and annualized share growth is at most 1%.

### On Sale

A Compounder must be at least 15% below its 52-week high and pass one valuation check. Trailing P/E must be at or below its 25th percentile or annual FCF yield at or above its 75th percentile. Comparisons use seven to ten paired fiscal year-ends, half weight on ties, positive earnings and available cash flow. Prices come from the last close within four days of fiscal year-end. Annual average shares can substitute for year-end shares.

**Review** excludes a stock from On Sale without changing its Compounder status. Annual flags include a 20% decline in net income or FCF from a positive base, a two-point margin decline or leverage above 2× EBITDA. Other checks cover successive sales slowdowns totaling five percentage points, a five-point drop in recent median ROIC, a 10% fall in FCF per share or P/E at or below half its historical median.

The latest quarter must end within 155 days and permit year-over-year comparisons. Flags include falling sales, sales growth at least five points below the previous year's growth rate or three-year trend, and a margin decline of at least two points.

### Deep Value

The screen requires at least $10 billion market cap, four profitable fiscal years in a row, positive latest annual FCF, Quality ≥ 75, Value ≥ 55, average ROIC ≥ 10% and net debt / EBITDA ≤ 2×.

- **Value** gives up to 40 points for normalized FCF yield from 0% to 10%. EV/EBITDA discounts to peers and the historical median each contribute up to 30. A 40% premium earns zero, parity earns 15 and a 40% discount earns 30.
- **Comparisons** approximate enterprise value with market cap plus net debt. Peer medians need four other issuers with positive multiples, preferring industry then sector. Historical medians need three of the last four fiscal year-end multiples.
- **Cash flow scenario** uses the lower of latest FCF and its three-year median. Normalized yield divides that amount by market cap. The per-share scenario assumes flat positive cash flow, a 10% required return and zero net borrowing. Margin of safety equals 1 − price / modeled value. The table's FCF yield uses the latest year alone.

Vane's scoring rules draw on [Buffett on durable returns](https://www.berkshirehathaway.com/letters/2007ltr.pdf#page=5) and [Burry on cash flow and enterprise value](https://forum.valuepickr.com/uploads/short-url/a0kYbq6dyyVGBEVODr6kemhLCxH.pdf#page=2). Scores alone cannot establish business quality or future returns.

### Historical replay

With a folder containing `statements.json` prepared by `scripts.screen_replay_inputs.company_history` from [SEC Company Facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), run `uv run --extra screener python -m scripts.screen_replay <folder> --download-prices`. Omit the flag to reuse `prices/`. The outputs are `replay.csv` and `observations.csv`.

The original 30-company sample has survivorship bias. Each June from 2015 through 2025 the replay uses earlier original filings, peers in that sample and the last June close. Portfolios rebalance equally at the next close and hold to the following July rebalance. Adjusted returns exclude costs, taxes and interest on idle cash.

## Backtest

Compare up to three portfolios of ten holdings each. Weights must be positive and total 100%. Set a cash reserve separately. All portfolios share dates, starting capital and monthly deposits.

| Public data | Coverage |
| --- | --- |
| [Thrift Savings Plan](https://catalog.data.gov/dataset/share-price-data) | 16 funds. The default compares the C Fund with 60% C and 40% F. Vane checks [share prices](https://www.tsp.gov/data/fund-price-history.csv) and bundles observations through December 15, 2026. |
| Stocks and ETFs | 45 series from Boris Marjanovic’s [Huge Stock Market Dataset, v3](https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs) ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)). The earliest start in 1990. All end November 10, 2017. |
| Cash and Sharpe ratio | The Federal Reserve Board's [three-month Treasury yield via FRED](https://fred.stlouisfed.org/series/DGS3MO). Bundled observations run through December 14, 2026 and can be extended with [Treasury rates](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics). |

[Local backtests](http://127.0.0.1:8765/?view=backtest) request Yahoo Finance adjusted closes for selected U.S. tickers. Missing sessions can shorten the shared history. The simulation excludes unfinished sessions and never substitutes unadjusted closes.

### Import prices

On the public site choose **Import price history**. Name each file after its ticker, such as `NVDA.csv`. Include `Date` in YYYY-MM-DD format and `Adj Close` or `Adjusted Close`. Each file must contain 2 to 35,000 daily prices. A batch can include up to 30 files totaling 20 MB.

Select the imported ticker under **Allocations**, then choose **Run backtest**. Imported prices replace matching archive tickers until the tab reloads. The files stay in the browser.

### Entry and rebalancing

| Entry strategy | Purchases from the initial investment after setting aside cash |
| --- | --- |
| Lump sum | Invest at the first shared close. |
| DCA | Split purchases over 2–120 months, starting at the first shared close and continuing on the first shared close of each following month. |
| Buy the dip | Allocate the full budget to one to ten increasing drops. Each tier buys once, at the next shared close after its threshold is reached. |
| Hybrid | Reserve the specified dollar amounts for dips and spread the remainder across the selected months. |

Dip orders use a separate target-weighted return index with the full shared price history available before the test. A dip already underway can trigger a purchase at the second shared close. Unfilled orders stay in cash and earn the historical Treasury rate when available. Uncovered intervals earn zero interest and trigger a warning when cash is held.

Deposits arrive on the first shared close of each following month. The reserve takes its target share and the rest buys fractional shares. Rebalancing restores holding weights at the first shared close of each selected interval. Pending cash stays separate until all orders fill. Rebalancing then resets the reserve too. **Never** leaves existing holdings in place.

### Performance

- **Balance** includes deposits. Returns, CAGR and drawdowns use [time-weighted daily returns](https://www.gipsstandards.org/standards/gips-standards-for-fiduciary-management-providers/gips-standards-handbook-for-fiduciary-management-providers/) excluding deposits. CAGR needs at least a year between closes.
- **Recovery** counts calendar days from the first low of the maximum drawdown to the first close regaining the prior peak. Deposits cannot end a drawdown. An unfinished recovery shows **Unrecovered**.
- **Sharpe ratio** divides [mean daily excess return by its sample standard deviation](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm) and multiplies by √252. Cash and Sharpe use the latest available three-month yield at each interval's starting close, prorated by elapsed days over [365 or 366 days](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/interest-rates-frequently-asked-questions). A yield older than seven days, a gap over seven days between closes, fewer than two returns or effectively zero dispersion leaves the ratio unavailable.

The results assume adjusted prices, fractional shares and no taxes, fees or slippage. They describe the selected holdings without reconstructing former index membership.
