import { expect, it } from "vitest";
import { companyTicker, suggestions } from "../../lib/tickerSearch";
import { normalizeTicker } from "../../lib/ticker";
import listings from "../../lib/listings.tsv?raw";

const matches = (text: string) => suggestions(text).map(row => row.ticker);

it("includes exchange-listed stocks, ADRs and ETFs omitted from the curated directory", () => {
  const symbols = listings.trimEnd().split(/\r?\n/).map(row => row.split("\t")[0]);
  expect(new Set(symbols).size).toBe(symbols.length);
  expect(symbols.length).toBeGreaterThan(10000);
  expect(symbols.filter(ticker => normalizeTicker(ticker) !== ticker)).toEqual([]);
  for (const ticker of ["REMX", "MELI", "ASTS", "CRWV", "NBIS", "SAP", "SGOV", "JEPI", "JEPQ", "VGT"]) {
    expect(matches(ticker.toLowerCase())[0]).toBe(ticker);
  }
});

it("matches fund names across punctuation, spacing and multiple keywords", () => {
  expect(suggestions(" remx ")[0]).toMatchObject({ticker: "REMX", name: "VanEck Rare Earth and Strategic Metals ETF"});
  for (const query of ["rare earth", "rare earth ETF", "van eck rare earth", "strategic metals"]) {
    expect(matches(query)).toContain("REMX");
  }
  expect(companyTicker("VanEck Rare Earth & Strategic Metals ETF")).toBe("REMX");
  expect(matches("S&P 500")).toContain("SPY");
  expect(matches("sp500")).toContain("VOO");
});

it("resolves unique names and aliases and keeps ambiguous share classes separate", () => {
  for (const [text, ticker] of [
    ["TSMC", "TSM"], ["Coca Cola", "KO"], ["McDonalds", "MCD"], ["JP Morgan", "JPM"],
    ["Apple Inc.", "AAPL"], ["Mercado Libre", "MELI"], ["CoreWeave", "CRWV"], ["Facebook", "META"],
    ["Data I/O", "DAIO"], ["ishares core 60/40 balanced allocation etf", "AOR"],
  ]) expect(companyTicker(text)).toBe(ticker);
  expect(matches("google").slice(0, 2).sort()).toEqual(["GOOG", "GOOGL"]);
  expect(companyTicker("Google")).toBeNull();
  expect(companyTicker("Berkshire Hathaway")).toBeNull();
  expect(matches("brk.b")[0]).toBe("BRK-B");
  expect(matches("brk-b")[0]).toBe("BRK-B");
});

it("keeps literal tickers, manual entries and backtest fund IDs out of name resolution", () => {
  expect(matches("")).toEqual(["SPY", "QQQ", "AAPL", "NVDA", "MSFT", "TSLA"]);
  expect(matches("sea")[0]).toBe("SEA");
  for (const input of ["SEA", "BRK.B", "TSP-C", "TSP2050", "TSP-LIN", "../SPY", "app/le", "ZZZZ", "ETF"]) {
    expect(companyTicker(input)).toBeUndefined();
  }
});
