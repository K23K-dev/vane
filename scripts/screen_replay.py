"""Small historical diagnostic on a fixed survivor sample. Run as python -m scripts.screen_replay."""

from __future__ import annotations

import argparse
import time
from math import prod
from pathlib import Path
from statistics import mean

import pandas as pd
import yfinance as yf

from quantdesk.screener.scan import add_peers, metrics
from scripts.screen_replay_inputs import annual_asof, load_history

# Fixed groups; never fill a small sector with unrelated companies.
GROUPS = {
    "Technology": "AAPL MSFT INTC CSCO IBM TXN ORCL",
    "Health Care": "JNJ PFE MRK ABT BMY AMGN",
    "Consumer Discretionary": "HD LOW MCD",
    "Consumer Staples": "WMT TGT COST KO PEP PG CL",
    "Industrials": "CAT DE HON MMM",
    "Energy": "XOM CVX COP",
}
SECTOR = {s: group for group, tickers in GROUPS.items() for s in tickers.split()}
# Other fractional Yahoo actions in this particular period/sample are spin-off adjustments.
SPLITS = {"AAPL": {"2014-06-09": 7, "2020-08-31": 4}, "CL": {"2013-05-16": 2},
          "KO": {"2012-08-13": 2}, "WMT": {"2024-02-26": 3}}


def download_prices(root, symbols):
    root.mkdir(parents=True, exist_ok=True)
    for symbol in [*symbols, "SPY"]:
        path = root / (symbol + ".csv")
        if not path.exists():
            prices = yf.Ticker(symbol).history(start="2009-01-01", auto_adjust=False,
                                                actions=True, raise_errors=True)
            prices.index = prices.index.strftime("%Y-%m-%d")
            prices[["Close", "Adj Close", "Stock Splits"]].to_csv(path)
            time.sleep(1)


def basis_price(frame, actions, splits, day, review):
    """Undo vendor adjustments, then put the price on the same split basis as the filing shares."""
    close = frame.loc[:day, "Close"].iloc[-1]
    return float(close * prod(r for d, r in actions.items() if d > day)
                 / prod(r for d, r in splits.items() if day < d <= review))


def observe(symbol, statements, prices, review):
    splits = SPLITS.get(symbol, {})
    years = annual_asof(statements, review, splits)
    if not years or not years[-1]["shares"]:
        return None
    actions = prices["Stock Splits"]
    adjustments = actions[actions > 0].to_dict()
    for row in years:
        if (row["shares"] and row["ebitda"] and row["ebitda"] > 0
                and row["cash"] is not None and row["debt"] is not None):
            cap = basis_price(prices, adjustments, splits, row["end"], review) * row["shares"]
            row["ev_multiple"] = (cap + row["debt"] - row["cash"]) / row["ebitda"]
    price = basis_price(prices, adjustments, splits, review, review)
    quote = dict(as_of=review, market_cap=price * years[-1]["shares"], price=price, high_52w=None, pe=None)
    return dict(symbol=symbol, sector=SECTOR[symbol], industry=SECTOR[symbol], cik=None,
                **quote, **metrics(quote, {"annual": years}))


def passes_quality(s):
    return (s["quality"] is not None and s["quality"] >= 75 and s["roic"] >= 10
            and s["net_leverage"] <= 2 and s["market_cap"] >= 10e9
            and s["profitable_years"] == 4 and s["fcf_yield"] > 0)


def replay(directory: Path):
    filings = load_history(directory)
    prices = {s: pd.read_csv(directory / "prices" / f"{s}.csv", index_col=0) for s in [*SECTOR, "SPY"]}
    calendar = prices["SPY"].index
    runs = []
    observations = []
    for year in range(2015, 2026):
        index = calendar.searchsorted(f"{year}-07-01")
        review, enter = calendar[index-1], calendar[index]
        exit_day = calendar[calendar.searchsorted(f"{year+1}-07-01")]
        stocks = [row for s in SECTOR if (row := observe(s, filings[s], prices[s], review))]
        add_peers(stocks)
        quality = [s["symbol"] for s in stocks if passes_quality(s)]
        value = [s["symbol"] for s in stocks if passes_quality(s) and (s["valuation"] or 0) >= 55]
        # No forward return is read until the screen has been frozen.
        returns = {s: float(frame.at[exit_day, "Adj Close"] / frame.at[enter, "Adj Close"] - 1)
                   for s, frame in prices.items()}
        for s in stocks:
            name = s["symbol"]
            observations.append(dict(review=review, symbol=name, quality=s["quality"], value=s["valuation"],
                                     quality_match=name in quality, value_match=name in value, total_return=returns[name]))
        runs.append(dict(review=review, enter=enter, exit=exit_day,
                         scored=sum(s["quality"] is not None for s in stocks),
                         both_scores=sum(s["quality"] is not None and s["valuation"] is not None for s in stocks),
                         quality_names=" ".join(quality), value_names=" ".join(value),
                         quality=mean(returns[s] for s in quality) if quality else 0.,
                         value=mean(returns[s] for s in value) if value else 0.,
                         sample=mean(returns[s] for s in SECTOR), spy=returns["SPY"]))
    pd.DataFrame(observations).to_csv(directory / "observations.csv", index=False)
    return pd.DataFrame(runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Folder containing statements.json and prices/")
    parser.add_argument("--download-prices", action="store_true")
    args = parser.parse_args()
    if args.download_prices:
        download_prices(args.directory / "prices", SECTOR)
    result = replay(args.directory)
    result.to_csv(args.directory / "replay.csv", index=False)
    print(result.to_string(index=False, float_format=lambda r: f"{r:.1%}"))
