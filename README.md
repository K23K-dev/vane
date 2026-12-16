# Vane

[Open Vane](https://vane.k23k.dev) to track U.S. markets, study past drawdowns, screen stocks and compare portfolios. The dashboard also covers earnings, options and Bitcoin.

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ with npm. Run these commands from the repository root.

```sh
npm --prefix web ci
npm --prefix web run build
uv run --locked --extra screener vane
```

Open [localhost:8765](http://127.0.0.1:8765). FastAPI serves both the API and the React app. The first local stock scan can take a few minutes.

## Public and local data

| Tool | Public site | Local app |
| --- | --- | --- |
| [Screener](https://vane.k23k.dev/?view=screener) | SEC 10-K data for up to 497 companies, updated weekly | S&P 500 and Nasdaq-100 scan with prices and valuations |
| [Backtest](https://vane.k23k.dev/?view=backtest) | 16 TSP funds, 45 stock and ETF histories through November 2017, or your own CSVs | Yahoo Finance adjusted prices for supported U.S. tickers |

CSV imports stay in your browser tab. The local Yahoo Finance feeds are for personal use.

## Tests

```sh
uv run --locked --extra dev --extra screener pytest
npm --prefix web test
```

## Guides

- [Screener scores, backtest calculations and CSVs](docs/research.md)
- [Market indicators, signals and data sources](docs/markets.md)
- [Development, GitHub Actions and deployment](docs/operations.md)
