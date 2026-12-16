// Yahoo uses a dash for share classes. TradingView and the logo feed use a dot.
export const yahooTicker = (value: string) => value.trim().toUpperCase().replace(".", "-");
export const displayTicker = (value: string) => value.replace(/-([A-Z])$/, ".$1");

// Backtests also accept fund IDs like TSP2050 and TSP-LIN, which aren't option symbols.
export function isPriceTicker(symbol: string) {
  return /^[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]{1,3})?$/.test(symbol);
}

export function normalizeTicker(value: string) {
  const symbol = yahooTicker(value);
  return /^[A-Z]{1,5}(?:-[A-Z])?$/.test(symbol) ? symbol : "";
}
