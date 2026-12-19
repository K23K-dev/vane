# Vane

[Vane](https://vane.k23k.dev) tracks U.S. markets, the economy and Bitcoin. Study market cycles, backtest portfolios, project their growth, explore options or check upcoming earnings and economic releases.

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ with npm. Run these commands from the repository root.

```sh
npm --prefix web ci
npm --prefix web run build
uv run --locked vane
```

Open [localhost:8765](http://127.0.0.1:8765). FastAPI serves both the API and the React app.

## Backtest data

- [Public backtests](https://vane.k23k.dev/?view=backtest) support 16 TSP funds and your own CSVs. The stock and ETF archive covers 45 tickers through November 2017. CSVs stay in your browser tab.
- Local backtests use Yahoo Finance adjusted prices for supported U.S. tickers. These feeds are for personal use.

## Tests

```sh
uv run --locked --extra dev pytest
npm --prefix web test
```

## Guides

- [Backtests, CSVs and portfolio projections](docs/research.md)
- [Market indicators, signals and data sources](docs/markets.md)
- [Development, GitHub Actions and deployment](docs/operations.md)
