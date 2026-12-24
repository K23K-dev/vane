import listings from "./listings.tsv?raw";
import curated from "./symbols.json";
import { yahooTicker } from "./ticker";

const shortcuts = ["SPY", "QQQ", "AAPL", "NVDA", "MSFT", "TSLA", "AMZN", "AMD", "META", "GOOGL", "IWM"];
const aliases: Record<string, string[]> = {
  "BRK-A": ["Berkshire Hathaway", "Berkshire Hathaway A"],
  "BRK-B": ["Berkshire Hathaway", "Berkshire Hathaway B"],
  COST: ["Costco"], CRWD: ["CrowdStrike"], DIS: ["Disney"], F: ["Ford"],
  GOOG: ["Google", "Alphabet"], GOOGL: ["Google", "Alphabet"],
  JPM: ["JP Morgan"], META: ["Facebook"], MSTR: ["MicroStrategy"],
  PLTR: ["Palantir"], REMX: ["VanEck Rare Earth", "Rare Earth and Strategic Metals"],
  SPCX: ["SpaceX"],
  TSM: ["TSMC", "Taiwan Semiconductor"], XYZ: ["Square"],
};

const limit = 10;

function words(text: string) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
    .replace(/\s+(?:incorporated|inc|corp|corporation|ltd|limited|plc)\.?$/, "")
    .replace(/\band\b/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
}

const key = (text: string) => words(text).replaceAll(" ", "");

function buildDirectory() {
  const exchange: Record<string, string> = Object.fromEntries(
    listings.trimEnd().split(/\r?\n/).map(row => row.split("\t")),
  );
  const names: Record<string, string> = {...exchange, ...curated};
  const tickers = new Set([
    ...shortcuts, ...Object.keys(aliases).filter(t => names[t]), ...Object.keys(curated), ...Object.keys(exchange),
  ]);
  // Keep familiar labels and search both those labels and the exchange names.
  const directory = Array.from(tickers, ticker => {
    const name = names[ticker];
    const labels = [name, ...(aliases[ticker] ?? [])];
    if (exchange[ticker] && exchange[ticker] !== name) labels.push(exchange[ticker]);
    const issuer = name.replace(/(?: class [a-z](?: adr)?| adr)$/i, "");
    if (issuer !== name) labels.push(issuer);
    return {ticker, name, keys: labels.map(key)};
  });
  return {directory, tickers, exchange};
}

// Allow the hosted Backtest bundle to omit the directory entirely.
const {directory, tickers, exchange} = /* @__PURE__ */ buildDirectory();

// A null result means several tickers share this name. An unknown name or
// literal symbol falls through to the caller's existing ticker validation.
export function companyTicker(value: string) {
  const raw = value.trim();
  if (tickers.has(yahooTicker(raw))) return;
  const query = key(raw);
  if (!query) return;
  // Some real labels contain slashes (Data I/O, 60/40 funds). Require the
  // literal label in these cases so path-like input can't become a symbol.
  const literal = raw.includes("/") || !/^[\p{L}\p{N}]/u.test(raw);
  let found: string | undefined;
  for (const {ticker, name, keys} of directory) {
    if (!keys.includes(query)) continue;
    if (literal && ![name, exchange[ticker]].some(label => label?.toLowerCase() === raw.toLowerCase())) continue;
    if (found) return null;
    found = ticker;
  }
  return found;
}

// Rank exact names above unrelated ticker prefixes without contacting a provider.
export function suggestions(value: string) {
  const symbol = yahooTicker(value);
  if (!symbol) return directory.slice(0, 6);
  const parts = words(value.trim()).split(" ");
  const query = parts.join("");
  const exact: typeof directory = [], companies: typeof directory = [], prefixes: typeof directory = [];
  const starts: typeof directory = [], contains: typeof directory = [], tokens: typeof directory = [];
  for (const entry of directory) {
    const {ticker, keys} = entry;
    if (ticker === symbol) exact.push(entry);
    else if (query && keys.includes(query)) companies.push(entry);
    else if (ticker.startsWith(symbol)) prefixes.push(entry);
    else if (query.length > 1 && keys.some(k => k.startsWith(query))) starts.push(entry);
    else if (query.length > 1 && keys.some(k => k.includes(query))) contains.push(entry);
    else if (parts.length > 1 && keys.some(k => parts.every(part => k.includes(part)))) tokens.push(entry);
  }
  return [...exact, ...companies, ...prefixes, ...starts, ...contains, ...tokens].slice(0, limit);
}
