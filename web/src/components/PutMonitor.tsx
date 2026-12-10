import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Bookmark, ChartNoAxesCombined, PencilLine, RefreshCw, Table2, Upload } from "lucide-react";
import { formatDate, formatDateTime } from "../lib/format";
import { pollVisible } from "../lib/refresh";
import { tradingViewChart } from "../lib/tradingView";
import QuoteSelect from "./QuoteSelect";
import {
  americanPut, daysToExpiration, expiryPnl, importPuts, loadPuts, positive, selectStrike,
  todayEastern, twoSided, type PutChain, type PutQuote,
} from "../lib/puts";
import "./PutMonitor.css";

type Vxn = { value: number; asOf: string };
type Observation = { kind: "bid" | "last trade"; premium: number; iv: number | null; observedAt: string | null; session?: string };
type Pin = { symbol: string; expiry: string; strike: number; baseline?: Observation };
type Manual = { spot: string; strike: string; expiry: string; bid: string; ask: string; iv: string };
const emptyManual: Manual = { spot: "", strike: "", expiry: "", bid: "", ask: "", iv: "" };
const pinKey = "disclosed.qqq.pinned-put.v1";
const money = (n?: number | null, digits = 2) => n == null || !Number.isFinite(n) ? "—" :
  n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits });
const signed = (n: number) => {
  const cents = Math.round(Math.abs(n) * 100);
  return (cents === 0 ? "" : n > 0 ? "+" : "−") + money(cents / 100, cents % 100 ? 2 : 0);
};
const number = (value: string) => value.trim() && positive(Number(value)) ? Number(value) : null;
const ivText = (iv?: number | null) => positive(iv) ? (iv * 100).toFixed(1) + "%" : "—";
const date = (value?: string | null) => value ? formatDate(value) : "—";
const nasdaqChain = "https://www.nasdaq.com/market-activity/etf/qqq/option-chain";
const cboeChain = "https://www.cboe.com/data/quotes/QQQ/options";

function readPin(): Pin | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(pinKey) ?? "null");
    if (value && typeof value === "object" && "symbol" in value && typeof value.symbol === "string"
      && "expiry" in value && typeof value.expiry === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.expiry)
      && "strike" in value && typeof value.strike === "number" && positive(value.strike)) {
      const pin: Pin = { symbol: value.symbol, expiry: value.expiry, strike: value.strike };
      const stored = (value as Pin).baseline;
      if (stored && (stored.kind === "bid" || stored.kind === "last trade") && positive(stored.premium)) {
        pin.baseline = {
          kind: stored.kind, premium: stored.premium, iv: positive(stored.iv) ? stored.iv : null,
          observedAt: typeof stored.observedAt === "string" && Number.isFinite(Date.parse(stored.observedAt)) ? stored.observedAt : null,
          session: typeof stored.session === "string" && /^\d{4}-\d{2}-\d{2}$/.test(stored.session) ? stored.session : undefined,
        };
      }
      return pin;
    }
  } catch { /* Storage is optional in private browsing. */ }
  return null;
}

function QuoteNotice({ issue, setup }: { issue?: string | null; setup?: boolean }) {
  return <div className="pm-quote-notice" role="status">
    <strong>No two-sided quotes for this expiration</strong>
    <a href={nasdaqChain} target="_blank" rel="noreferrer">View Nasdaq chain<ArrowUpRight size={13} aria-hidden="true"/></a>
    {issue && <p className="pm-provider-issue">{issue}</p>}
    {setup && <details className="pm-details pm-quote-setup"><summary>Connect delayed quotes</summary>
      <p><a href="https://www.optionsprofitcalculator.com/api-signup.html" target="_blank" rel="noreferrer">Options Profit Calculator Free<ArrowUpRight size={12} aria-hidden="true"/></a> requires email and card verification. Set <code>OPC_API_KEY</code> in the app’s <code>.env</code> file, then select Refresh.</p>
    </details>}
  </div>;
}

function QuoteTable({ quotes, selected, onSelect, issue, setup }: {
  quotes: PutQuote[]; selected?: string; onSelect: (symbol: string) => void;
  issue?: string | null; setup?: boolean;
}) {
  const rows = [...quotes].sort((a, b) => b.strike - a.strike);
  const showBid = rows.some(row => positive(row.bid));
  const showAsk = rows.some(row => positive(row.ask));
  useEffect(() => {
    const current = document.getElementById("qqq-selected-strike");
    const list = document.getElementById("qqq-chain-scroll");
    if (list && current) {
      const top = current.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
      if (top < list.scrollTop + 42 || top > list.scrollTop + list.clientHeight - 50) list.scrollTop = Math.max(0, top - list.clientHeight / 2);
    }
  }, [selected]);
  return <>
    {!rows.some(twoSided) && <QuoteNotice issue={issue} setup={setup}/>}
    <div className="pm-table-scroll" id="qqq-chain-scroll">
    <table className="pm-chain-table">
      <caption className="sr-only">QQQ puts, descending strike. Select a strike to analyze its contract.</caption>
      <thead><tr><th>Strike</th>{showBid && <th>Bid</th>}{showAsk && <th>Ask</th>}<th>Last</th><th title="Contract implied volatility">IV</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.symbol} className={row.symbol === selected ? "pm-active" : ""} id={row.symbol === selected ? "qqq-selected-strike" : undefined}>
        <th scope="row"><button type="button" onClick={() => onSelect(row.symbol)} aria-pressed={row.symbol === selected} aria-label={"Select $" + row.strike + " put"}>{money(row.strike, Number.isInteger(row.strike) ? 0 : 2)}</button></th>
        {showBid && <td>{money(row.bid)}</td>}{showAsk && <td>{money(row.ask)}</td>}<td>{money(row.last_price)}</td>
        <td>{positive(row.iv) ? ivText(row.iv) : positive(row.trade_iv_estimate)
          ? <span title="Estimated IV at last trade">{ivText(row.trade_iv_estimate)} <abbr aria-label="estimated at last trade">trade est.</abbr></span> : "—"}</td>
      </tr>)}</tbody>
    </table>
  </div></>;
}

function Payoff({ spot, strike, fill }: { spot: number; strike: number; fill: number }) {
  const [selection, setSelection] = useState<number | null>(null);
  const even = strike - fill;
  const low = Math.max(0, Math.floor(Math.min(spot * .8, even - spot * .04) * 100) / 100);
  const high = Math.ceil(Math.max(spot, strike) * 1.06 * 100) / 100;
  const lowPnl = expiryPnl(strike, fill, low);
  const credit = fill * 100;
  const x = (price: number) => 100 * (price - low) / (high - low);
  const y = (pnl: number) => 6 + 88 * (credit - pnl) / (credit - lowPnl);
  const zeroY = y(0);
  const evenX = x(even);
  const strikeX = x(strike);
  const boundPrice = (price: number) => Math.max(low, Math.min(high, Math.round(price * 100) / 100));
  const price = boundPrice(selection ?? spot);
  const pnl = expiryPnl(strike, fill, price);
  const pointX = x(price);
  const pointY = y(pnl);
  // Keep the zero label clear of either endpoint when the premium is small.
  const axisValues = [credit, ...(zeroY > 14 && zeroY < 86 ? [0] : []), lowPnl];
  function selectPointer(event: React.PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (width > 0) setSelection(boundPrice(low + (high - low) * (event.clientX - left) / width));
  }
  function selectKey(event: React.KeyboardEvent<HTMLDivElement>) {
    let next: number;
    switch (event.key) {
      case "Home": next = low; break;
      case "End": next = high; break;
      case "ArrowLeft": case "ArrowDown": next = price - .01; break;
      case "ArrowRight": case "ArrowUp": next = price + .01; break;
      case "PageDown": next = price - 1; break;
      case "PageUp": next = price + 1; break;
      default: return;
    }
    event.preventDefault();
    setSelection(boundPrice(next));
  }
  return <section className="pm-payoff" aria-label="Expiration payoff">
    <div className="pm-payoff-head">
      <h3>Expiration P&amp;L</h3>
      <dl className="pm-payoff-reading">
        <div><dt>QQQ at expiration</dt><dd>{money(price)}</dd></div>
        <div><dt>Profit / loss</dt><dd className={pnl < -.005 ? "pm-negative" : pnl >= .005 ? "pm-positive" : undefined}>{signed(pnl)}</dd></div>
      </dl>
    </div>
    <figure>
      <div className="pm-plot">
        <div className="pm-plot-surface" role="slider" tabIndex={0} aria-label="QQQ price at expiration"
          aria-valuemin={low} aria-valuemax={high} aria-valuenow={price}
          aria-valuetext={money(price) + ", profit / loss " + signed(pnl)}
          onPointerDown={selectPointer} onPointerMove={selectPointer}
          onPointerLeave={event => { if (event.pointerType === "mouse") setSelection(null); }}
          onBlur={() => setSelection(null)} onKeyDown={selectKey}>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {[6, 28, 50, 72, 94].map(tick => <line key={tick} x1="0" x2="100" y1={tick} y2={tick} className="pm-gridline"/>)}
            <polygon points={`0,${zeroY} 0,94 ${evenX},${zeroY}`} className="pm-loss-area"/>
            <polygon points={`${evenX},${zeroY} ${strikeX},6 100,6 100,${zeroY}`} className="pm-gain-area"/>
            <line x1="0" x2="100" y1={zeroY} y2={zeroY} className="pm-zero"/>
            <line x1={evenX} x2={evenX} y1="0" y2="100" className="pm-guide"/>
            <line x1="0" y1="94" x2={evenX} y2={zeroY} className="pm-loss-line"/>
            <polyline points={`${evenX},${zeroY} ${strikeX},6 100,6`} className="pm-payout-line"/>
            <line x1={pointX} x2={pointX} y1="0" y2="100" className="pm-crosshair"/>
          </svg>
          <span aria-hidden="true" className="pm-point" style={{ left: pointX + "%", top: pointY + "%" }}/>
        </div>
        <div className="pm-plot-axis" aria-hidden="true">
          {axisValues.map(value => <span key={value} style={{ top: y(value) + "%" }}>{signed(value)}</span>)}
        </div>
        <div className="pm-plot-prices" aria-hidden="true">
          {[low, (low + high) / 2, high].map(tick => <span key={tick}>{money(tick, high - low >= 10 ? 0 : 2)}</span>)}
        </div>
      </div>
      <figcaption>QQQ price at expiration</figcaption>
    </figure>
  </section>;
}

export default function PutMonitor({ vxn }: { vxn?: Vxn | null }) {
  const [pin, setPin] = useState<Pin | null>(readPin);
  const [expiry, setExpiry] = useState(() => pin && pin.expiry >= todayEastern() ? pin.expiry : "");
  const [symbol, setSymbol] = useState<string | null>(pin?.symbol ?? null);
  const [data, setData] = useState<PutChain | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const [manualMode, setManualMode] = useState(false);
  const [manual, setManual] = useState<Manual>(emptyManual);
  const [fillChoice, setFillChoice] = useState("bid");
  const [reference, setReference] = useState<string | null>(null);
  const [scenarioIv, setScenarioIv] = useState<string | null>(null);
  const [pinWarning, setPinWarning] = useState("");
  const [importing, setImporting] = useState(false);
  const [csv, setCsv] = useState<{ initial: PutChain; file?: File } | null>(null);
  const [importMessage, setImportMessage] = useState("");
  const importFile = useRef<HTMLInputElement>(null);
  const importRequest = useRef<AbortController | null>(null);
  const displayedExpiry = expiry || data?.expiry || "";
  const latestExpiry = useRef(displayedExpiry);
  useEffect(() => { latestExpiry.current = displayedExpiry; }, [displayedExpiry]);
  useEffect(() => () => importRequest.current?.abort(), []);

  async function openFile(file?: File) {
    if (!file || importRequest.current) return;
    const controller = new AbortController();
    importRequest.current = controller;
    setImporting(true);
    setImportMessage("");
    try {
      const result = await importPuts(file, controller.signal);
      if (controller.signal.aborted) return;
      const next = result.expirations.includes(latestExpiry.current) ? latestExpiry.current : result.expiry || "";
      if (next !== latestExpiry.current) {
        setSymbol(null);
        setScenarioIv(null);
        setFillChoice("bid");
      }
      setExpiry(next);
      setCsv({ initial: result, file: result.import_scope === "browser" ? file : undefined });
      setVersion(value => value + 1);
      setImportMessage("CSV imported.");
    } catch (reason) {
      if (!controller.signal.aborted) setImportMessage(reason instanceof Error ? reason.message : "The CSV could not be imported.");
    } finally {
      if (importRequest.current === controller) importRequest.current = null;
      if (!controller.signal.aborted) setImporting(false);
    }
  }

  function refreshOnline() {
    importRequest.current?.abort();
    importRequest.current = null;
    setImporting(false);
    setImportMessage("");
    setCsv(null);
    setExpiry(expiry || data?.expiry || "");
    setVersion(value => value + 1);
  }

  useEffect(() => {
    let lastResult: PutChain | null = null;
    setLoading(true);
    setError("");
    return pollVisible(async (signal, background) => {
      const today = todayEastern();
      const requested = expiry || (lastResult?.expiry && lastResult.expiry >= today ? lastResult.expiry : "");
      const imported = csv?.initial.expirations.includes(requested) ?? false;
      const file = imported ? csv?.file : undefined;
      try {
        // A tab's file cannot change between checks. Ask the server to validate
        // it again on its expiry day, a new day, or at the seven-day age limit.
        if (file && background && lastResult?.quote_as_of && requested > today &&
            todayEastern(new Date(lastResult.fetched_at)) === today &&
            Date.now() - Date.parse(lastResult.quote_as_of) < 7 * 86_400_000) return;
        let result: PutChain;
        if (file && csv) {
          result = !background && requested === csv.initial.expiry && Date.now() - Date.parse(csv.initial.fetched_at) < 60_000
            ? csv.initial : await importPuts(file, signal, requested);
        } else {
          result = await loadPuts(requested, signal, !background && version > 0, imported);
        }
        if (signal.aborted) return;
        // A failed provider fetch can be a 200 with an empty chain. A retired
        // expiration, in contrast, must stop showing the previous contracts.
        const retiring = requested && (requested < today || (result.expirations.length > 0 && !result.expirations.includes(requested)));
        if (background && !imported && lastResult?.puts.length && !result.puts.length && !retiring && lastResult.expiry && lastResult.expiry >= today) return;
        lastResult = result;
        setData(result);
        setSymbol(previous => selectStrike(result.puts, result.spot, previous)?.symbol ?? previous);
        setError("");
      } catch (reason) {
        if (!signal.aborted && (file || !lastResult?.puts.length || (lastResult.expiry && lastResult.expiry < today))) {
          setData(null);
          setError(file && reason instanceof Error ? reason.message : "The option chain is unavailable.");
        }
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    });
  }, [expiry, version, csv]);

  const activeChain = !loading && !error;
  const contract = useMemo(() => activeChain ? selectStrike(data?.puts ?? [], data?.spot ?? null, symbol) : undefined, [data, symbol, activeChain]);
  const strike = manualMode ? number(manual.strike) : activeChain ? contract?.strike ?? null : null;
  const spot = manualMode ? number(manual.spot) : activeChain ? data?.spot ?? null : null;
  const exp = manualMode ? manual.expiry : activeChain ? data?.expiry ?? "" : "";
  const dte = manualMode ? daysToExpiration(exp) : data?.dte ?? null;
  const bid = manualMode ? number(manual.bid) : contract?.bid ?? null;
  const ask = manualMode ? number(manual.ask) : contract?.ask ?? null;
  const hasQuote = twoSided({ bid, ask });
  const spread = hasQuote && bid !== null && ask !== null ? ask - bid : null;
  const midpoint = spread !== null && bid !== null ? bid + spread / 2 : null;
  const historical = !manualMode && !hasQuote && positive(contract?.last_price) && !!contract?.last_trade_at;
  const indicativePrice = hasQuote ? (fillChoice === "mid" ? midpoint : bid) : historical ? contract?.last_price : null;
  const fill = positive(strike) && positive(indicativePrice) && indicativePrice <= strike && dte !== null ? indicativePrice : null;
  const breakeven = positive(strike) && fill !== null ? strike - fill : null;
  const cushion = positive(spot) && breakeven !== null ? 100 * (spot - breakeven) / spot : null;
  const referenceText = reference ?? (positive(vxn?.value) ? String(vxn.value) : "");
  const referenceValue = number(referenceText);
  const reportedIv = manualMode ? number(manual.iv) : historical ? (contract?.trade_iv_estimate ?? 0) * 100 : (contract?.iv ?? 0) * 100;
  const override = !manualMode && scenarioIv !== null;
  const iv = override ? number(scenarioIv) : reportedIv;
  const useTradeInputs = historical && positive(contract?.trade_iv_estimate);
  const eod = data?.quote_kind === "end_of_day";
  const quoteDay = data?.quote_date || (data?.quote_as_of ? todayEastern(new Date(data.quote_as_of)) : undefined);
  const session = eod ? quoteDay : undefined;
  const useQuoteInputs = !manualMode && !useTradeInputs && (eod || (data?.quote_dte != null && !!data?.quote_as_of));
  const spotAtQuote = data?.spot_as_of && (data.quote_as_of
    ? Date.parse(data.spot_as_of) === Date.parse(data.quote_as_of)
    : todayEastern(new Date(data.spot_as_of)) === session);
  const matchedSpot = spotAtQuote ? data?.spot : null;
  const quoteDays = data?.quote_dte ?? (session ? daysToExpiration(exp, session) : null);
  const modelSpot = useTradeInputs ? contract?.trade_spot : useQuoteInputs ? matchedSpot : spot;
  const modelDays = useTradeInputs ? contract?.trade_dte : useQuoteInputs ? quoteDays : dte;
  const rate = useTradeInputs ? contract?.trade_rate : 0.04;
  const dividend = useTradeInputs ? contract?.trade_dividend : 0.006;
  const difference = useMemo(() => {
    if (!positive(modelSpot) || !positive(strike) || !positive(modelDays) || !positive(iv) || !positive(referenceValue) || rate == null || dividend == null) return null;
    const current = americanPut(modelSpot, strike, modelDays, iv, rate, dividend);
    const baseline = americanPut(modelSpot, strike, modelDays, referenceValue, rate, dividend);
    return current === null || baseline === null ? null : (current - baseline) * 100;
  }, [modelSpot, strike, modelDays, iv, referenceValue, rate, dividend]);

  function selectExpiry(next: string) {
    setExpiry(next); setVersion(0); setSymbol(null); setScenarioIv(null); setFillChoice("bid");
    if (next !== expiry) setLoading(true);
  }
  function selectContract(next: string) { setSymbol(next); setScenarioIv(null); setFillChoice("bid"); }
  function savePin(next: Pin | null) {
    try {
      if (next) localStorage.setItem(pinKey, JSON.stringify(next)); else localStorage.removeItem(pinKey);
      setPin(next); setPinWarning("");
    } catch { setPinWarning("This browser could not save the pinned contract."); }
  }
  function openManual() {
    if (!manual.strike && !manual.spot && !manual.expiry) setManual({
      ...emptyManual, spot: data?.spot?.toString() ?? "", strike: contract?.strike.toString() ?? "", expiry: data?.expiry ?? "",
    });
    setManualMode(true); setScenarioIv(null); setFillChoice("bid");
  }
  const pinIsActive = !!pin && pin.symbol === contract?.symbol;
  const observation: Observation | undefined = !manualMode && contract
    ? twoSided(contract)
      ? { kind: "bid", premium: contract.bid, iv: contract.iv, observedAt: data?.quote_as_of ?? null, session }
      : historical && positive(contract.last_price)
        ? { kind: "last trade", premium: contract.last_price, iv: contract.trade_iv_estimate ?? null, observedAt: contract.last_trade_at }
        : undefined
    : undefined;
  const baseline = pin?.baseline;
  const newer = baseline?.session && observation?.session
    ? observation.session > baseline.session
    : baseline?.observedAt && observation?.observedAt && Date.parse(observation.observedAt) > Date.parse(baseline.observedAt);
  const premiumChange = pinIsActive && observation && baseline && observation.kind === baseline.kind && newer
    ? (observation.premium - baseline.premium) * 100 : null;
  const observed = data?.quote_as_of ? formatDateTime(data.quote_as_of) : quoteDay ? date(quoteDay) : "";
  let bidAskLabel = observed ? "Provider bid / ask" : "Undated bid / ask";
  if (eod) bidAskLabel = "End-of-day bid / ask" + (session ? " · " + date(session) : "");
  else if (quoteDay && quoteDay < todayEastern()) bidAskLabel = "Prior-session bid / ask · " + observed;
  else if (data?.quote_kind === "delayed") bidAskLabel = "Delayed bid / ask" + (observed ? " · " + observed : "");
  if (data?.quote_cached) bidAskLabel = "Saved bid / ask · " + (observed || formatDateTime(data.fetched_at));
  const status = manualMode ? "Broker quote" : historical ? "Historical last trade" : hasQuote ? bidAskLabel : "Quote unavailable";
  const modelIvLabel = manualMode ? "Entered contract IV" : override ? "Scenario IV" : useTradeInputs ? "Estimated IV at last trade" : "Provider contract IV";
  const today = todayEastern();
  const availableExpirations = data?.expirations ?? csv?.initial.expirations ?? [];
  const expiryOptions = availableExpirations.map(day => {
    const days = daysToExpiration(day, today);
    const label = formatDate(day, today);
    return { value: day, label: days === null ? label + " · expired" : label + " (" + days + "d)", disabled: days === null };
  });
  if (expiry && !availableExpirations.includes(expiry)) expiryOptions.unshift({ value: expiry, label: formatDate(expiry, today) + " · unavailable", disabled: true });
  const showQuoteSetup = data?.import_scope !== "browser" && data?.quote_setup_required;

  return <main className="pm-page">
    <header className="pm-header">
      <h1>QQQ put monitor</h1>
      <div className="pm-market">
        <div><span><a href={tradingViewChart("qqq")} target="_blank" rel="noreferrer" aria-label="View QQQ on TradingView">QQQ share price<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{money(data?.spot)}</strong></div>
        <div><span><a href={tradingViewChart("vxn")} target="_blank" rel="noreferrer" aria-label="View VXN on TradingView">VXN · 30-day index volatility<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{positive(vxn?.value) ? vxn.value.toFixed(2) : "—"}</strong></div>
      </div>
    </header>
    <div className="pm-workspace">
      <section className="pm-chain" aria-label="Choose a QQQ put">
        <div className="pm-mode" role="group" aria-label="Quote source">
          <button type="button" aria-pressed={!manualMode} onClick={() => { setManualMode(false); setScenarioIv(null); }}><Table2 aria-hidden="true"/>Option chain</button>
          <button type="button" aria-pressed={manualMode} onClick={openManual}><PencilLine aria-hidden="true"/>Enter a quote</button>
        </div>
        {manualMode ? <div className="pm-inputs">
          <div className="pm-field-grid">{([
            ["spot", "QQQ share price ($)"], ["strike", "Strike price ($)"], ["bid", "Bid per share ($)"],
            ["ask", "Ask per share ($)"], ["expiry", "Expiration"], ["iv", "Contract IV (%)"],
          ] as const).map(([key, label]) => <label key={key}>{label}<input type={key === "expiry" ? "date" : "number"}
            min={key === "expiry" ? todayEastern() : "0.01"} step={key === "expiry" ? undefined : "any"}
            value={manual[key]} onChange={event => setManual({ ...manual, [key]: event.target.value })}/></label>)}</div>
          {positive(bid) && positive(ask) && ask < bid && <p className="pm-error" role="alert">Ask must be at least the bid.</p>}
          {exp && dte === null && <p className="pm-error" role="alert">Choose an unexpired contract.</p>}
          {positive(strike) && positive(indicativePrice) && indicativePrice > strike && <p className="pm-error" role="alert">The premium exceeds the strike. Check the per-share quote.</p>}
        </div> : <>
          <div className="pm-chain-head">
            <QuoteSelect label="Expiration" value={expiry || data?.expiry || ""} options={expiryOptions} onChange={selectExpiry}/>
            <button className="pm-secondary" type="button" disabled={loading} onClick={refreshOnline}><RefreshCw aria-hidden="true"/>Refresh</button>
          </div>
          {loading ? <p className="pm-empty" role="status">Loading QQQ option chain…</p>
            : data?.puts.length ? <QuoteTable quotes={data.puts} selected={contract?.symbol} onSelect={selectContract} issue={data.quote_issue} setup={showQuoteSetup}/>
            : <div className="pm-empty"><h3>{error || "No contracts available"}</h3><button type="button" className="pm-link" onClick={openManual}>Enter a broker quote</button>
              {expiry && <button type="button" className="pm-secondary" onClick={() => selectExpiry("")}>Load default expiration</button>}
              {(data?.quote_issue || showQuoteSetup) && <QuoteNotice issue={data?.quote_issue} setup={showQuoteSetup}/>}</div>}
          <div className="pm-csv-actions">
            <button type="button" className="pm-link" disabled={importing} onClick={() => importFile.current?.click()}>
              <Upload aria-hidden="true"/>{importing ? "Importing…" : "Import CSV"}
            </button>
            <input hidden type="file" accept=".csv,text/csv" aria-label="QQQ option chain CSV" ref={importFile}
              onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void openFile(file); }}/>
            <a href={cboeChain} target="_blank" rel="noreferrer">View Cboe chain<ArrowUpRight size={12} aria-hidden="true"/></a>
          </div>
          {importMessage && <p className="pm-import-message" role="status">{importMessage}</p>}
          {data && <details className="pm-details pm-source-notes"><summary>Quote details</summary>
            <dl><dt>Source</dt><dd>{data.source}</dd>
              {data.spot_as_of && <><dt>QQQ price</dt><dd>{formatDateTime(data.spot_as_of)}</dd></>}
              {vxn?.asOf && <><dt>VXN</dt><dd>{date(vxn.asOf)}</dd></>}
              {data.quote_as_of && <><dt>Bid / ask</dt><dd>{formatDateTime(data.quote_as_of)}</dd></>}
              {session && <><dt>Quote session</dt><dd>{date(session)}</dd></>}
              {contract?.last_trade_at && <><dt>Last trade</dt><dd>{formatDateTime(contract.last_trade_at)}</dd></>}
            </dl>
            {data.quote_issue && data.puts.some(twoSided) && !data.warnings.includes(data.quote_issue) && <p>{data.quote_issue}</p>}
            {data.warnings.length > 0 && <ul>{data.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
          </details>}
        </>}
        {pin && <div className="pm-saved" aria-label="Pinned contract"><div><strong>Pinned QQQ {money(pin.strike, Number.isInteger(pin.strike) ? 0 : 2)} put · {date(pin.expiry)}</strong>
          {baseline && <span>Pinned {baseline.kind} {money(baseline.premium)} / share{positive(baseline.iv) ? " · " + (baseline.kind === "last trade" ? "est. IV " : "IV ") + ivText(baseline.iv) : ""}{baseline.session ? " · " + date(baseline.session) + " close" : ""}</span>}
          {premiumChange !== null && <span className="pm-pin-change">Premium change {signed(premiumChange)} / contract</span>}
          </div>
          {pin.expiry >= todayEastern() && (!pinIsActive || manualMode) && <button type="button" className="pm-link" onClick={() => { setManualMode(false); selectExpiry(pin.expiry); selectContract(pin.symbol); }}>Open</button>}
          <button type="button" className="pm-link" onClick={() => savePin(null)}>Remove</button></div>}
        {pinWarning && <p className="pm-error" role="status">{pinWarning}</p>}
      </section>
      <section className="pm-analysis" aria-label="Contract analysis">
        <div className="pm-contract"><div className="pm-contract-head">
          <h2>{positive(strike) ? "QQQ " + money(strike, Number.isInteger(strike) ? 0 : 2) + " put" : "Select a contract"}</h2>
          {!manualMode && activeChain && contract && exp && <button type="button" className="pm-secondary" aria-pressed={pinIsActive}
          onClick={() => savePin(pinIsActive ? null : { expiry: exp, symbol: contract.symbol, strike: contract.strike, baseline: observation })}><Bookmark aria-hidden="true"/>{pinIsActive ? "Pinned" : "Pin contract"}</button>}</div>
        <div className="pm-credit-head"><span>{status}</span>{hasQuote && <QuoteSelect inline label="Assumed fill" value={fillChoice} onChange={setFillChoice}
          options={[{ value: "bid", label: "Bid" }, { value: "mid", label: "Midpoint" }]}/>}</div>
        {(positive(bid) || positive(ask)) && <dl className="pm-selected-quote" aria-label="Selected contract quote">
          <div><dt>Bid / share</dt><dd>{money(bid)}</dd></div>
          <div><dt>Ask / share</dt><dd>{money(ask)}</dd></div>
          {spread !== null && positive(midpoint) && <div><dt>Spread / share</dt><dd>{money(spread)} <small>{(100 * spread / midpoint).toFixed(1)}% of mid</small></dd></div>}
        </dl>}
        <dl className="pm-metrics">
          <div><dt>{historical ? "Scenario credit" : "Gross credit"}</dt><dd>{money(fill === null ? null : fill * 100)}</dd>{positive(fill) && positive(strike) && <small>{(100 * fill / strike).toFixed(2)}% of reserved cash</small>}</div>
          <div><dt>Cash for 100 shares</dt><dd>{money(positive(strike) ? strike * 100 : null, 0)}</dd></div>
          <div><dt>Break-even at expiry</dt><dd>{money(breakeven)}</dd>{cushion !== null && <small>{Math.abs(cushion).toFixed(2)}% {cushion >= 0 ? "below" : "above"} spot</small>}</div>
        </dl></div>
        <section className="pm-vol"><div className="pm-vol-head"><h3><ChartNoAxesCombined aria-hidden="true"/>Modeled IV difference per contract</h3><strong>{difference === null ? "—" : signed(Math.round(difference))}</strong></div>
          <div className="pm-field-grid">
            <label>{modelIvLabel} (%)<input type="number" min="0.01" max="500" step="any"
              value={manualMode ? manual.iv : override ? scenarioIv : positive(reportedIv) ? Number(reportedIv.toFixed(2)).toString() : ""}
              placeholder={manualMode ? "Enter in broker quote" : "Enter assumed IV"} readOnly={manualMode} onChange={e => setScenarioIv(e.target.value)}/></label>
            <label>Reference IV (%)<input type="number" min="0.01" max="500" step="any" value={referenceText} title={reference === null && positive(vxn?.value) ? "VXN" : undefined} placeholder="Enter reference IV" onChange={e => setReference(e.target.value)}/></label>
          </div>
          {(reference !== null && positive(vxn?.value) || override) && <div className="pm-reference">
            {reference !== null && positive(vxn?.value) && <button type="button" className="pm-link" onClick={() => setReference(null)}>Use VXN</button>}
            {override && <button type="button" className="pm-link" onClick={() => setScenarioIv(null)}>Reset contract IV</button>}</div>}
          <details className="pm-details"><summary>Model and assumptions</summary>
            <p>American put priced at both IVs using a 64-step binomial tree. Payoffs exclude fees and interest on cash.</p>
            {useTradeInputs ? <p>Both estimates use the last trade’s underlying price, remaining time, prior Treasury bill rate ({ivText(rate)}), and fund dividend yield ({ivText(dividend)}).</p>
              : <p>The scenario assumes a 4% annual interest rate and a 0.6% dividend yield.</p>}
          </details>
        </section>
        {positive(spot) && positive(strike) && fill !== null && <Payoff spot={spot} strike={strike} fill={fill}/>}
      </section>
    </div>
  </main>;
}
