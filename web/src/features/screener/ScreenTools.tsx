import { ChevronDown } from "lucide-react";
import { Menu } from "./Flyout";
import { allFields, formatValue } from "./catalog";
import { bondFunds, columnLabel, sortValue, type Asset, type Stock, type StockRow } from "./screen";
import { hostedScreener } from "./source";

function escapeCsv(value: number | string | null | undefined) {
  const safe = typeof value === "string" && /^[\s]*[=+@-]/.test(value) ? "'" + value : String(value ?? "");
  return '"' + safe.replaceAll('"', '""') + '"';
}

export function resultsCsv(rows: StockRow[], asset: Asset, columns: string[], asOf: string, source?: string, scope = "") {
  const fund = asset === "bond" && scope;
  const headings = ["As of", ...(fund ? ["Fund"] : []), fund ? "Holding ID" : asset === "bond" ? "CUSIP" : "Symbol", "Name", "Group", ...(source ? ["Local source"] : []),
    ...columns.slice(1).map(key => columnLabel(key, asset))];
  const body = rows.map(row => [asOf, ...(fund ? [fund] : []), row.symbol, row.name, row.sector, ...(source ? [source] : []), ...columns.slice(1).map(key => {
    const v = sortValue(row, key);
    if (v == null) return "";
    const unit = allFields.get(key)?.metric.unit;
    return unit === "date" || unit === "time" ? formatValue(key, v) : v;
  })]);
  return [headings, ...body].map(r => r.map(escapeCsv).join(",")).join("\r\n");
}

function nameFor(scope: string, asset: Asset) {
  if (asset === "bond") return scope ? scope + " holdings" : "Treasuries";
  return scope === "sp500" ? "S&P 500" : scope === "nasdaq100" ? "Nasdaq-100" : "US";
}

export function MarketMenu({asset, scope, chooseScope, memberships}: {
  asset: Asset; scope: string; chooseScope: (scope: string) => void;
  memberships?: ReadonlyMap<string, Stock[]>;
}) {
  const title = nameFor(scope, asset);
  const label = asset === "bond" ? "Bond market" : "Market";
  return <Menu label={label} title={title} className="tv-market tv-bordered" trigger={<>
    <span className="us-flag" aria-hidden="true"/>{title}<ChevronDown size={15}/></>}>
    {close => {
      function choose(next: string) { chooseScope(next); close(); }
      return <>
        <h3>{asset === "bond" ? "Bond market" : "United States"}</h3>
        {asset === "bond" ? <>
          {["", ...bondFunds].map(fund => <button key={fund} aria-pressed={scope === fund} onClick={() => choose(fund)}>
            {nameFor(fund, asset)}<small>{fund === "LQD" ? "Investment grade" : fund ? "High yield" : "U.S. Treasury"}</small>
          </button>)}
          <p>{hostedScreener() ? "Corporate holdings reflect dated SEC Form N-PORT filings."
            : "Corporate prices and yields come from dated iShares holdings."}</p>
        </> : <>
          <button aria-pressed={!scope} onClick={() => choose("")}>{asset === "etf" ? "US ETFs" : "US stocks"}<small>{asset === "etf" ? "All exchanges" : "NYSE + Nasdaq"}</small></button>
          {asset === "stock" && <>
            <button aria-pressed={scope === "sp500"} disabled={memberships?.get("sp500")?.length === 0}
              onClick={() => choose("sp500")}>S&P 500</button>
            <button aria-pressed={scope === "nasdaq100"} disabled={memberships?.get("nasdaq100")?.length === 0}
              onClick={() => choose("nasdaq100")}>Nasdaq-100</button>
          </>}
        </>}
      </>;
    }}
  </Menu>;
}
