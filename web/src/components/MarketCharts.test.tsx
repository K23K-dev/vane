import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { MarketSnapshot } from "../lib/market";
import MarketOverview from "./MarketOverview";

vi.mock("./MarketCalendar", () => ({ default: () => null }));

const indicators = [
  ["spy", "S&P 500", "AMEX:SPY"], ["qqq", "Nasdaq-100", "NASDAQ:QQQ"],
  ["vxn", "Nasdaq volatility", "CBOE:VXN"], ["treasury10y", "10-year Treasury", "FRED:DGS10"],
  ["yield_curve", "Yield curve", "FRED:T10Y2Y"], ["cape", "Shiller P/E", "MULTPL:SHILLER_PE_RATIO_MONTH"],
];
const sectorTickers = ["XLC", "XLY", "XLP", "XLE", "XLF", "XLV", "XLI", "XLB", "XLRE", "XLK", "XLU"];

it("opens the selected series and each sector's exact TradingView chart", () => {
  const data: MarketSnapshot = {
    as_of: "2026-12-09", warnings: [],
    indicators: indicators.map(([id, label]) => ({
      id, label, unit: "index", value: 100, change: 1, change_pct: 1, as_of: "2026-12-09",
      history: [], source: "Original source", source_url: `https://example.com/${id}`, note: null,
    })),
    sectors: sectorTickers.map((ticker, i) => ({
      ticker, name: ticker, as_of: "2026-12-09", day_pct: i, month_pct: -i, ytd_pct: 0,
    })),
  };
  render(<MarketOverview data={data} loading={false} error="" onRefresh={() => {}}/>);
  for (const [id, label, symbol] of indicators) {
    fireEvent.click(screen.getByRole("button", { name: `View ${label} history` }));
    const panel = within(screen.getByRole("region", { name: `${label} history` }));
    const chart = panel.getByRole("link", { name: `View ${label} on TradingView` });
    expect(chart).toHaveAttribute("href", `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`);
    expect(chart).toHaveAttribute("target", "_blank");
    expect(panel.getByRole("link", { name: "Original source" })).toHaveAttribute("href", `https://example.com/${id}`);
  }
  fireEvent.click(screen.getByRole("button", { name: "1M" }));
  for (const ticker of sectorTickers) {
    expect(screen.getByRole("link", { name: `View ${ticker} on TradingView` }))
      .toHaveAttribute("href", `https://www.tradingview.com/chart/?symbol=AMEX%3A${ticker}`);
  }
});
