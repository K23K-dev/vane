import type { Bar } from "../../features/technicals/types";

export function bars(prices: number[], inverse = false): Bar[] {
  return prices.map((price, i) => {
    const close = inverse ? 220 - price : price;
    return {
      date: new Date(Date.UTC(2024, 0, i + 1)).toISOString().slice(0, 10),
      open: close, high: close + 1, low: close - 1, close,
    };
  });
}
