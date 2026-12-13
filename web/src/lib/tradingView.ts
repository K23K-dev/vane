import { displayTicker } from "./ticker";

const indicators = new Map<string, string>([
  ["spy", "AMEX:SPY"],
  ["qqq", "NASDAQ:QQQ"],
  ["btc", "KRAKEN:BTCUSD"],
  ["vix", "CBOE:VIX"],
  ["vxn", "CBOE:VXN"],
  ["effr", "FRED:EFFR"],
  ["treasury10y", "FRED:DGS10"],
  ["yield_curve", "FRED:T10Y2Y"],
  ["cape", "MULTPL:SHILLER_PE_RATIO_MONTH"],
]);

const sectorEtfs = new Set(["XLC", "XLY", "XLP", "XLE", "XLF", "XLV", "XLI", "XLB", "XLRE", "XLK", "XLU"]);

function chartUrl(symbol: string): string {
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`;
}

export function tradingViewStockChart(ticker: string, exchange?: string | null): string {
  const symbol = displayTicker(ticker);
  return chartUrl(exchange ? `${exchange}:${symbol}` : symbol);
}

export function tradingViewChart(id: string): string | undefined {
  const symbol = sectorEtfs.has(id) ? `AMEX:${id}` : indicators.get(id);
  if (symbol) return chartUrl(symbol);
}
