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

## Local stock, ETF and bond screener

Open the [Screener](http://127.0.0.1:8765/?view=screener) for NYSE and Nasdaq stocks. Choose **US** to switch to the S&P 500 or Nasdaq-100. Switch to U.S. ETFs or bonds from **Stock Screener**. Results start with up to 50 matches. Scroll near the end to see the next 50. The [Neon database](docs/screener/neon.md) stores daily stock and ETF listings and calculated fields. The [GitHub Actions workflow](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) is scheduled 20 minutes after the market closes, even when your computer is off. Advanced filters reuse [cached results](docs/screener/market-cache.md) and load more values as you scroll. A count marked **loaded** is provisional. For a market-wide ranking use **Table → Check all listings**.

The API keeps the [full exchange directories](docs/screener/directory-coverage.csv). The screener searches, sorts and filters all stocks and ETFs with a positive regular-session price. Listings return on refresh once a price is available. **Extended hours** shows pre-market and after-hours prices and changes from completed five-minute bars.

Explore statements, estimates, fund costs, distributions and market data. Choose **Add filter** to browse categories or search. Click a condition to edit it, or use the table’s **+** to add a column. Try **Price** above **SMA 200D** and **RSI 14** between 40 and 65.

Under **Bonds**, use **Treasuries** to switch between individual Treasury issues and dated corporate holdings from LQD and HYG. Auction results, accepted buybacks and fund valuations have different dates and methods. There are no live dealer quotes.

The [current picker](docs/screener/implementation.md) covers **431 of 491 audited entries** across stocks (237), ETFs (115) and bonds (79). The original audit mapped 473 entries, including [64 of the 82 original gaps](docs/screener/follow-up.md). The [filter review](docs/screener/filter-review.md) explains which fields were removed. Missing inputs stay blank and exclude the row from conditions that require them.

The 1M, 2M and 3M windows use 21, 42 and 63 trading sessions. Prices are completed closes from Yahoo Finance. Returns and drawdowns use adjusted prices, and Sharpe uses the same three-month Treasury series as [Backtest](docs/research.md). These are historical comparisons. The screener runs locally for personal use.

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
