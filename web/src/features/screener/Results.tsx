import { Fragment, memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp, Plus, Search } from "lucide-react";
import { ListingLogo } from "./ListingLogo";
import { signedPct } from "../../lib/format";
import { displayTicker } from "../../lib/ticker";
import { tradingViewStockChart } from "../../lib/tradingView";
import { batchSize, columnLabel, type Asset, type Column, type Period, type Sort, type ScreenState, type StockRow } from "./screen";
import { allFields as fields, formatValue, metricValue } from "./catalog";

const loadAhead = 5;
const addColumnWidth = 36;
const trendWidth = 162;

function metricWidth(key: Column) {
  if (["S041", "S043", "S259"].includes(key)) return 98;
  if (["S005", "S162", "E007"].includes(key)) return 110;
  if (key === "pe") return 92;
  const unit = fields.get(key)?.metric.unit;
  if (unit === "text") return 170;
  return unit === "date" || unit === "price" || unit === "usd" ? 122 : 108;
}

const priceFormat = new Intl.NumberFormat("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});

// Size once for all matches so loading the next batch never shifts the columns.
// The 122px minimum also covers sub-dollar prices with four decimal places.
function listingWidths(columns: Column[], width: number, rows: StockRow[]) {
  const largest = rows.reduce((max, row) => Math.max(max, row.price ?? 0), 0);
  const sample = priceFormat.format(largest);
  const digits = sample.replace(/\D/g, "").length;
  // Allow 24px for padding, 28px for " USD", and round up Geist's 14px tabular glyph widths.
  const price = Math.max(122, 24 + 28 + digits * 9 + (sample.length - digits) * 4);
  const name = 328;
  // Distribute spare width only among the metrics following the name and price.
  const metrics = columns.slice(2).map(metricWidth);
  const fixed = name + price + addColumnWidth + (columns.includes("change") ? trendWidth : 0);
  const spare = Math.max(0, width - fixed - metrics.reduce((total, size) => total + size, 0));
  return [name, price, ...metrics.map(size => size + spare / metrics.length)];
}

function tone(value: number | null) {
  return value && value > 0 ? "market-up" : value && value < 0 ? "market-down" : "";
}

function Trend({ values }: { values: number[] }) {
  const id = useId();
  const min = Math.min(...values), range = Math.max(...values) - min;
  const path = values.map((price, i) => {
    const x = i * 112 / (values.length - 1);
    const y = range ? 32 - (price - min) / range * 29 : 17;
    return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
  }).join("");
  return <svg viewBox="0 0 112 36" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
      <stop stopColor="currentColor" stopOpacity=".20"/>
      <stop offset="1" stopColor="currentColor" stopOpacity="0"/>
    </linearGradient></defs>
    <path d={path + "V36H0Z"} fill={"url(#" + id + ")"}/>
    <path d={path} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
  </svg>;
}

type Props = {
  asset: Asset;
  holdings?: boolean;
  resetKey: ScreenState;
  onVisible?: (symbols: string) => void;
  partial?: boolean;
  busy?: boolean;
  onMore?: (target: number) => void;
  search: string; onSearch: (value: string) => void; addColumn: (anchor: HTMLElement) => void;
  columns: Column[];
  rows: StockRow[];
  sort: Sort;
  onSort: (by: Column) => void;
  period: Period;
};

function cell(row: StockRow, by: Column, asset: Asset) {
  const label = columnLabel(by, asset);
  switch (by) {
    case "price": return <td key={by} className="stock-price">{row.price == null ? "—" : <>{row.price.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:row.price < 1 ? 4 : 2})}<small> USD</small></>}</td>;
    case "change": return <Fragment key={by}>
      <td className={"stock-trend " + tone(row.change)}>{row.change != null ? <Trend values={row.history}/> : "—"}</td>
      <td className={"stock-return " + tone(row.change)}>{signedPct(row.change)}</td>
    </Fragment>;
    case "sharpe": return <td key={by} data-label={label}>{row.sharpe?.toFixed(2) ?? "—"}</td>;
    case "drawdown": return <td key={by} data-label="Max drop">{signedPct(row.drawdown)}</td>;
    case "pe": return <td key={by} data-label={label}>{row.pe == null ? "—" : row.pe.toFixed(1) + "×"}</td>;
    case "growth": return <td key={by} data-label={label} className={tone(row.growth)}>{signedPct(row.growth)}</td>;
    default: {
      const value = metricValue(row, by);
      if (typeof value === "string" &&
        ((by === "B936" && value.startsWith("https://www.sec.gov/Archives/edgar/data/")) ||
         (by === "B937" && value.startsWith("https://www.verizon.com/about/sites/default/files/")))) {
        return <td key={by} data-label={label}><a href={value} target="_blank" rel="noopener noreferrer">
          {by === "B936" ? "Prospectus" : "Impact report"}</a></td>;
      }
      const unit = fields.get(by)?.metric.unit;
      const full = formatValue(by, value);
      const compactAt = by === "S162" || by === "E107" ? 1e4 : 1e6;
      const display = by === "S041" && typeof value === "number" ? signedPct(value) : typeof value === "number" && Math.abs(value) >= compactAt && (unit === "usd" || unit === "shares")
        ? value.toLocaleString("en-US", {notation: "compact", maximumFractionDigits: 2,
          ...(unit === "usd" ? {style: "currency", currency: "USD"} : {})}) : full;
      const title = [full, fields.get(by)?.metric.hint, row.retrieved && "Retrieved " + row.retrieved].filter(Boolean).join(" · ");
      return <td key={by} data-label={label} title={title}
        className={unit === "text" ? "stock-text" : by === "S041" && typeof value === "number" ? tone(value) : ""}>{display}</td>;
    }
  }
}

type RowProps = Pick<Props, "columns" | "asset" | "holdings"> & {
  row: StockRow; index: number; measure: (el: HTMLTableRowElement | null) => void;
};

// Scrolling usually replaces only one or two rows. Leave the other cells and logos intact.
const ResultRow = memo(function ResultRow({row, index, measure, columns, asset, holdings}: RowProps) {
  const bond = asset === "bond";
  const symbol = row.listed_symbol ?? displayTicker(row.symbol);
  const name = bond && !holdings && columns.includes("B015")
    ? row.name.replace(/ · \d{4}-\d{2}-\d{2}$/, "") : row.name;
  return <tr data-index={index} aria-rowindex={index + 2} ref={measure}>
    <th scope="row"><div className="stock-identity">
      {bond ? <div className="bond-name" title={row.name + " · " + symbol}>
        <strong>{name}</strong><span>{symbol}</span></div> : <>
      <ListingLogo symbol={row.symbol} name={row.name} logo={row.logo} etf={asset === "etf"}/>
      <a href={tradingViewStockChart(row.symbol)} target="_blank" rel="noopener noreferrer"
        title={[row.name, row.exchange, row.sector, "Open in TradingView"].filter(Boolean).join(" · ")}>
        <strong>{symbol}</strong>
        <span>{row.name.replace(/(?: -)? (?:Common Stock|Ordinary Shares|Common Shares)$/i, "")}</span>
      </a></>}
    </div></th>
    {columns.slice(1).map(by => cell(row, by, asset))}<td className="tv-end"/>
  </tr>;
});

export default function Results({ rows, sort, onSort, period, columns, asset, holdings, resetKey,
    onVisible, partial, busy, onMore, search, onSearch, addColumn }: Props) {
  const bond = asset === "bond";
  const viewport = useRef<HTMLDivElement>(null);
  const estimate = useRef(46);
  // Filter and rank the full directory, but grow the scrollbar one batch at a time.
  const [limit, setLimit] = useState(batchSize);
  const count = Math.min(limit, rows.length);
  const virtual = useVirtualizer<HTMLDivElement, HTMLTableRowElement>({
    count,
    getScrollElement: () => viewport.current,
    estimateSize: () => estimate.current,
    overscan: 8,
  });
  // Mobile uses stacked cards. Re-estimate their height when columns or the
  // available width change, then let the virtualizer measure individual rows.
  const columnKey = columns.join(",");
  const width = virtual.scrollRect?.width;
  const widths = useMemo(() => bond ? undefined : listingWidths(columns, width ?? 0, rows), [bond, columns, width, rows]);
  useLayoutEffect(() => {
    const first = viewport.current?.querySelector<HTMLTableRowElement>("tr[data-index]");
    if (first?.offsetHeight) {
      estimate.current = first.offsetHeight;
      virtual.measure();
    }
  }, [virtual, columnKey, width, !!rows.length]);
  useLayoutEffect(() => {
    if (viewport.current) viewport.current.scrollTop = 0;
    setLimit(batchSize);
  }, [resetKey]);

  const items = virtual.getVirtualItems();
  const first = items[0], last = items.at(-1);
  // Use the actual viewport, not the overscan buffer. A tall viewport may
  // need another batch before it has any scrollable content.
  const lastVisible = virtual.range?.endIndex ?? -1;
  useLayoutEffect(() => {
    const panel = viewport.current;
    if (!panel || !count || lastVisible < count - loadAhead) return;
    // After a search or sort, the virtualizer can still report the old range
    // until the browser delivers the scroll-to-top event.
    if (panel.scrollTop === 0 && panel.scrollHeight > panel.clientHeight) return;
    if (count < rows.length || (onMore && !busy)) setLimit(count + batchSize);
    if (onMore && !busy && rows.length < count + batchSize) onMore(count + batchSize);
  }, [lastVisible, count, rows.length, onMore, busy]);

  // Seed the table before layout has provided a viewport size.
  const start = first?.index ?? 0;
  const end = last ? last.index + 1 : Math.min(count, 16);
  const visible = useMemo(() => rows.slice(start, end), [rows, start, end]);
  const symbols = onVisible && !virtual.isScrolling ? visible.map(row => row.symbol).join(",") : undefined;
  useEffect(() => {
    if (symbols !== undefined) onVisible?.(symbols);
  }, [symbols, onVisible]);

  const span = columns.length + 1 + Number(columns.includes("change"));
  function spacer(height: number) {
    return height > 0 ? <tr aria-hidden="true" className="stock-spacer" style={{height}}><td colSpan={span}/></tr> : null;
  }
  const label = (bond ? "Bond" : asset === "stock" ? "Stock" : "ETF") + " screener results";
  const countLabel = rows.length.toLocaleString("en-US");
  const countHint = partial ? "Count and ranking cover loaded listings. Scroll for more or use Table → Check all listings." : undefined;
  return <div className="panel stock-results" ref={viewport} tabIndex={0} role="region" aria-label={label} aria-busy={!!busy}>
    <table className={"stock-table" + (bond ? " bond-table" : "") + (columns.length >= 9 ? " dense-table" : "")}
      aria-label={label} aria-rowcount={rows.length + 1}>
      <thead><tr>
        {columns.map((by, index) => {
          const selected = by === sort.by;
          const Icon = sort.ascending ? ArrowUp : ArrowDown;
          return <Fragment key={by}>
            {by === "change" && <th scope="col" className="stock-trend" style={{width: trendWidth}}>{period}M trend</th>}
            <th scope="col" data-column={by} data-unit={fields.get(by)?.metric.unit} style={{width: widths?.[index]}}
              aria-sort={selected ? (sort.ascending ? "ascending" : "descending") : undefined}>
              {by === "symbol" && <label className={"tv-search" + (search ? " typing" : "")}>
                <Search size={19} strokeWidth={1.6}/><input type="search" value={search} aria-label="Search symbols"
                  placeholder={bond ? "Search bonds" : "Search symbols"} onChange={e => onSearch(e.target.value)}/>
              </label>}
              <button type="button" onClick={() => onSort(by)} title={fields.get(by)?.metric.hint}>
                {selected && <Icon aria-hidden="true" size={14}/>}
                {by === "symbol" ? <span>{columnLabel(by, asset)}<b title={countHint}>
                  {partial ? busy && !rows.length ? "…" : countLabel + " loaded" : countLabel}
                </b></span> : columnLabel(by, asset)}
              </button>
            </th>
          </Fragment>;
        })}
        <th className="tv-plus" style={{width: addColumnWidth}}><button aria-label="Add column" title="Add column" onClick={e => addColumn(e.currentTarget)}>
          <Plus size={22} strokeWidth={1.5}/></button></th>
      </tr></thead>
      <tbody>
        {spacer(first?.start ?? 0)}
        {visible.map((row, offset) => <ResultRow key={row.symbol}
          index={start + offset} measure={virtual.measureElement} row={row} columns={columns}
          asset={asset} holdings={holdings}/>)}
        {spacer(virtual.getTotalSize() - (last?.end ?? end * estimate.current))}
      </tbody>
    </table>
  </div>;
}
