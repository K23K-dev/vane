# Backtest and projection

[Public backtest](https://vane.k23k.dev/?view=backtest) · [Run locally](../README.md#run-locally)

Compare up to three portfolios of ten holdings each. Weights must be positive and total 100%. Set a cash reserve separately. All portfolios share dates, starting capital and monthly deposits.

| Public data | Coverage |
| --- | --- |
| [Thrift Savings Plan](https://catalog.data.gov/dataset/share-price-data) | 16 funds. The default compares the C Fund with 60% C and 40% F. Vane checks [share prices](https://www.tsp.gov/data/fund-price-history.csv) and bundles observations through December 15, 2026. |
| Stocks and ETFs | 45 series from Boris Marjanovic’s [Huge Stock Market Dataset, v3](https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs) ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)). The earliest start in 1990. All end November 10, 2017. |
| Cash and Sharpe ratio | The Federal Reserve Board's [three-month Treasury yield via FRED](https://fred.stlouisfed.org/series/DGS3MO). Bundled observations run through December 14, 2026 and can be extended with [Treasury rates](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics). |

[Local backtests](http://127.0.0.1:8765/?view=backtest) request Yahoo Finance adjusted closes for selected U.S. tickers. Missing sessions can shorten the shared history. The simulation excludes unfinished sessions and never substitutes unadjusted closes.

## Import prices

On the public site choose **Import price history**. Name each file after its ticker, such as `NVDA.csv`. Include `Date` in YYYY-MM-DD format and `Adj Close` or `Adjusted Close`. Each file must contain 2 to 35,000 daily prices. A batch can include up to 30 files totaling 20 MB.

Select the imported ticker under **Allocations**, then choose **Run backtest**. Imported prices replace matching archive tickers until the tab reloads. The files stay in the browser.

## Entry and rebalancing

| Entry strategy | Purchases from the initial investment after setting aside cash |
| --- | --- |
| Lump sum | Invest at the first shared close. |
| DCA | Split purchases over 2–120 months, starting at the first shared close and continuing on the first shared close of each following month. |
| Buy the dip | Allocate the full budget to one to ten increasing drops. Each tier buys once, at the next shared close after its threshold is reached. |
| Hybrid | Reserve the specified dollar amounts for dips and spread the remainder across the selected months. |

Dip orders use a separate target-weighted return index with the full shared price history available before the test. A dip already underway can trigger a purchase at the second shared close. Unfilled orders stay in cash and earn the historical Treasury rate when available. Uncovered intervals earn zero interest and trigger a warning when cash is held.

Deposits arrive on the first shared close of each following month. The reserve takes its target share and the rest buys fractional shares. Rebalancing restores holding weights at the first shared close of each selected interval. Pending cash stays separate until all orders fill. Rebalancing then resets the reserve too. **Never** leaves existing holdings in place.

## Performance

- **Balance** includes deposits. Returns, CAGR and drawdowns use [time-weighted daily returns](https://www.gipsstandards.org/standards/gips-standards-for-fiduciary-management-providers/gips-standards-handbook-for-fiduciary-management-providers/) excluding deposits. CAGR needs at least a year between closes.
- **Recovery** counts calendar days from the first low of the maximum drawdown to the first close regaining the prior peak. Deposits cannot end a drawdown. An unfinished recovery shows **Unrecovered**.
- **Sharpe ratio** divides [mean daily excess return by its sample standard deviation](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm) and multiplies by √252. Cash and Sharpe use the latest available three-month yield at each interval's starting close, prorated by elapsed days over [365 or 366 days](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/interest-rates-frequently-asked-questions). A yield older than seven days, a gap over seven days between closes, fewer than two returns or effectively zero dispersion leaves the ratio unavailable.

The results assume adjusted prices, fractional shares and no taxes, fees or slippage. They describe the selected holdings without reconstructing former index membership.

## Projection

Enter your starting balance and monthly deposit, or run a backtest and choose a portfolio under **Start from**. This copies its ending balance and monthly deposit. The projection starts today and uses the three annual returns you set. Historical CAGR is shown for reference only.

Each scenario compounds at a constant monthly rate equivalent to the annual return. Deposits arrive at month-end and increase after every 12 payments. **Today’s dollars** adjusts balances and each deposit for inflation and treats the goal as today’s purchasing power. The goal date is the first month the balance reaches the target.

These examples exclude taxes and fees. The shaded area spans the lower and higher scenarios and carries no probability estimate. Projection inputs stay in memory until you reload or close the page.
