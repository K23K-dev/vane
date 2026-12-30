# Vane

[Vane](https://vane.k23k.dev) tracks U.S. markets and Bitcoin. Study market cycles, backtest portfolios, project their growth, explore options or check upcoming earnings and economic releases.

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ with npm. Run these commands from the repository root.

```sh
npm --prefix web ci
npm --prefix web run build
uv run --locked vane
```

Open [localhost:8765](http://127.0.0.1:8765). FastAPI serves both the API and the React app.

## Screener

Open the [screener](https://vane.k23k.dev/?view=screener) without signing in. Stocks and ETFs use the latest completed session published to Neon. Technical and fundamental fields cover the values published so far. The [hosted reader](docs/screener/neon.md#hosted-screener) cannot trigger provider downloads or update the database.

Choose **Stock Screener → Bonds** for Treasury issues. Use the **Treasuries** dropdown to switch to LQD or HYG corporate holdings. The [hosted bond lists](docs/operations.md#refresh-the-hosted-bond-screener) show dated Treasury data and SEC filings. Corporate values per $100 reflect each fund’s valuation on its reporting date.

### Local stocks, ETFs and bonds

Open the [Screener](http://127.0.0.1:8765/?view=screener) for NYSE and Nasdaq stocks. Choose **US** to switch to the S&P 500 or Nasdaq-100. Switch to U.S. ETFs or bonds from **Stock Screener**. Results start with up to 50 matches. Scroll near the end to see the next 50. The [Neon database](docs/screener/neon.md) stores daily stock and ETF listings and calculated fields. The [GitHub Actions workflow](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) is scheduled 20 minutes after the market closes, even when your computer is off. After close, scheduled jobs calculate daily indicators for both markets. Filters and sorts check all eligible listings automatically, even while the first 50 matches are on screen. **Pause** and **Resume** control an unfinished scan.

The API keeps the [full exchange directories](docs/screener/directory-coverage.csv). The screener searches, sorts and filters all stocks and ETFs with a positive regular-session price. Listings return on refresh once a price is available. Stock and ETF filters use regular-session data only.

Explore statements, estimates, fund costs, distributions and market data. Choose **Add filter** to browse categories or search. Click a condition to edit it, or use the table’s **+** to add a column. Try **Price** above **SMA 200D** and **RSI 14** between 40 and 65.

Under **Bonds**, use **Treasuries** to switch between individual Treasury issues and dated corporate holdings from LQD and HYG. Auction results, accepted buybacks and fund valuations have different dates and methods. There are no live dealer quotes.

The [current picker](docs/screener/implementation.md) offers **198 stock filters and 96 ETF filters**, including Vane's own fields. Across stocks, ETFs and bonds, it covers 349 of the 491 entries in the [original audit](docs/screener/README.md). The [filter review](docs/screener/filter-review.md) explains which fields were removed. Missing inputs stay blank and exclude the row from conditions that require them.

The 1M, 2M and 3M windows use 21, 42 and 63 trading sessions. Prices are completed closes from Yahoo Finance. Returns and drawdowns use adjusted prices, and Sharpe uses the same three-month Treasury series as [Backtest](docs/research.md). These are historical comparisons. The screener is for personal use.

## Backtest data

- [Public backtests](https://vane.k23k.dev/?view=backtest) support 16 TSP funds and a historical archive of 45 stocks and ETFs through November 2017.
- Local backtests use Yahoo Finance adjusted prices for supported U.S. tickers. These feeds are for personal use.

## Tests

```sh
uv run --locked --extra dev pytest
npm --prefix web test
```

## Guides

- [Backtests and portfolio projections](docs/research.md)
- [Screener implementation and verification](docs/screener/implementation.md)
- [Market indicators, signals and data sources](docs/markets.md)
- [Development, GitHub Actions and deployment](docs/operations.md)
