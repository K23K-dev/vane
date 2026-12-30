# Backtest and projection

[Public backtest](https://vane.k23k.dev/?view=backtest) · [Run locally](../README.md#run-locally)

Compare up to three portfolios of ten holdings each. Weights must be positive and total 100%. Set a cash reserve separately. All portfolios share dates, starting capital and monthly deposits.

| Public data | Coverage |
| --- | --- |
| [Thrift Savings Plan](https://catalog.data.gov/dataset/share-price-data) | 16 funds. The default compares the C Fund with 60% C and 40% F. Vane checks [share prices](https://www.tsp.gov/data/fund-price-history.csv) and bundles observations through December 15, 2026. |
| Stocks and ETFs | 45 series from Boris Marjanovic’s [Huge Stock Market Dataset, v3](https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs) ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)). The earliest start in 1990. All end November 10, 2017. |
| Cash and Sharpe ratio | The Federal Reserve Board's [three-month Treasury yield via FRED](https://fred.stlouisfed.org/series/DGS3MO). Bundled observations run through December 14, 2026 and can be extended with [Treasury rates](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics). |

[Local backtests](http://127.0.0.1:8765/?view=backtest) request Yahoo Finance adjusted closes for selected U.S. tickers. Missing sessions can shorten the shared history. The simulation excludes unfinished sessions and never substitutes unadjusted closes.

## Entry and rebalancing

Enter initial investments and monthly deposits to the nearest cent. Pending purchases use whole cents. Backtests following the latest date update when you reopen the view on another Eastern date. Choosing an end date pins it.

| Entry strategy | Purchases from the initial investment after setting aside cash |
| --- | --- |
| Lump sum | Invest at the first shared close. |
| DCA | Split purchases over 2–120 months, starting at the first shared close and continuing on the first shared close of each following month. |
| Buy the dip | Allocate the full budget to one to ten increasing drops. Each tier buys once, at the next shared close after its threshold is reached. |
| Hybrid | Reserve the specified dollar amounts for dips and spread the remainder across the selected months. |

Dip orders use a separate target-weighted return index with the full shared price history available before the test. A dip already underway can trigger a purchase at the second shared close. Unfilled orders stay in cash and earn the historical Treasury rate when available. Uncovered intervals earn zero interest and trigger a warning when cash is held.

Deposits arrive on the first shared close of each following month. The reserve takes its target share and the rest buys fractional shares. Rebalancing restores holding weights at the first shared close of each selected interval. Pending cash stays separate until all orders fill. Rebalancing then resets the reserve too. **Never** leaves existing holdings in place.

## Performance

Sparse daily prices can hide losses and inflate annualized statistics. Vane flags years with insufficient coverage as partial and withholds Sharpe for that run. Drawdowns and recoveries still use the available closes.

- **Balance** includes deposits. Returns, CAGR and drawdowns use [time-weighted daily returns](https://www.gipsstandards.org/standards/gips-standards-for-fiduciary-management-providers/gips-standards-handbook-for-fiduciary-management-providers/) excluding deposits. CAGR needs at least a year between closes.
- **Recovery** counts calendar days from the first low of the maximum drawdown to the first close regaining the prior peak. Deposits cannot end a drawdown. An unfinished recovery shows **Unrecovered**.
- **Sharpe ratio** divides [mean daily excess return by its sample standard deviation](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm) and multiplies by √252. Cash and Sharpe use the latest available three-month yield at each interval's starting close, prorated by elapsed days over [365 or 366 days](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/interest-rates-frequently-asked-questions). A yield older than seven days, a gap over seven days between closes, fewer than two returns or effectively zero dispersion leaves the ratio unavailable.

The results assume adjusted prices, fractional shares and no taxes, fees or slippage. They describe the selected holdings without reconstructing former index membership.

## Projection

If a holding has older history but lacks a close within seven days before the requested start, Vane leaves the historical rate unavailable. You can enter a custom rate instead.

Projection opens with 50% VOO and 50% JAAA. **Reset** restores this mix and retries failed price requests. Locally, both use their historical returns. The hosted build uses the 2017 archive for VOO and an editable 0% assumption for JAAA because the archive has no JAAA prices.

Choose **Add holding**, then press Enter or select a suggestion to confirm the ticker. Cancel leaves the portfolio unchanged. Adding a holding scales the existing weights proportionally, with a minimum of 0.01% per holding after rounding.

Enter your starting balance and monthly deposit, or choose a portfolio under **Start from** to copy only its backtest ending balance and monthly deposit. The projection starts today. Choose up to ten holdings with positive weights totaling 100%.

Each holding starts with its historical compound annual growth rate (CAGR) for the selected period, when available. If a holding has less history, its calculation starts at the first available price. Hover over a historical percentage to see the dates used. Public projections use the TSP funds and historical archive above. Local projections use Yahoo Finance adjusted closes. You can enter a custom annual return from −50% to 50% for any ticker, even without history. Select the historical percentage to follow it again.

Each holding compounds monthly at its projected rate. The starting balance and month-end deposits follow the target weights. Deposits increase after every 12 payments. Rebalancing restores the weights every 1, 3 or 12 months from the start. **Never** lets existing holdings drift. Portfolio CAGR excludes deposits and inflation. Projections exclude taxes and fees.

**Today’s dollars** adjusts balances and each deposit for inflation and treats the goal as today’s purchasing power. The goal date marks the first time the balance reaches the target. The ending surplus or shortfall uses the final balance, even if you reached the goal earlier.

**Growth** shows contributions and investment gains or losses. With multiple holdings, select **By ticker** to see each holding’s projected balance. Inputs stay in memory as you switch tabs until you reload or close the page.
