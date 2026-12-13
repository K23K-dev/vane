// Yahoo uses a dash for share classes. TradingView and the logo feed use a dot.
export const yahooTicker = (value: string) => value.trim().toUpperCase().replace(".", "-");
export const displayTicker = (value: string) => value.replace(/-([A-Z])$/, ".$1");

export function normalizeTicker(value: string) {
  const symbol = yahooTicker(value);
  return /^[A-Z]{1,5}(?:-[A-Z])?$/.test(symbol) ? symbol : "";
}
