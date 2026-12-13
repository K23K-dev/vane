import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, Bookmark, Check, RefreshCw, Search } from "lucide-react";
import { formatDate, formatDateTime, money, signed, todayEastern } from "../../lib/format";
import { pollVisible } from "../../lib/refresh";
import { normalizeTicker } from "../../lib/ticker";
import { recentlyLoaded, useTabCache } from "../../lib/tabCache";
import { tradingViewChart, tradingViewStockChart } from "../../lib/tradingView";
import Payoff from "./Payoff";
import Dropdown from "../../components/Dropdown";
import {
  daysToExpiration, expirationPosition, loadChain, positive, selectStrike,
  twoSided, type OptionChain, type OptionSide,
} from "./options";
import "./OptionsMonitor.css";

type Observation = { kind: "bid" | "last trade"; premium: number; iv: number | null; observedAt: string | null; session?: string };
type Pin = { symbol: string; expiry: string; strike: number; baseline?: Observation };
const tickerKey = "disclosed.put-ticker.v1";
const pinKey = (ticker: string, side: OptionSide) => "disclosed." + ticker.toLowerCase() + ".pinned-" + side + ".v1";
const strikePrice = (strike: number) => money(strike, Number.isInteger(strike) ? 0 : 2);
const ivText = (iv?: number | null) => positive(iv) ? (iv * 100).toFixed(1) + "%" : "—";
function lastTicker() {
  try { return normalizeTicker(localStorage.getItem(tickerKey) ?? "") || "QQQ"; }
  catch { return "QQQ"; }
}

function TickerSearch({ ticker, onSelect }: { ticker: string; onSelect: (ticker: string) => void }) {
  const [draft, setDraft] = useState(ticker);
  const [invalid, setInvalid] = useState(false);
  const messageId = useId();
  return <form className="pm-search" role="search" aria-label="Find an option chain" onSubmit={event => {
    event.preventDefault();
    const next = normalizeTicker(draft);
    if (!next) { setInvalid(true); return; }
    setDraft(next);
    onSelect(next);
  }}>
    <div className="pm-search-field">
      <Search size={16} aria-hidden="true"/>
      <input type="search" aria-label="Stock or ETF ticker" placeholder="Ticker" value={draft}
        autoComplete="off" autoCapitalize="characters" spellCheck={false} enterKeyHint="search"
        aria-invalid={invalid} aria-describedby={invalid ? messageId : undefined}
        onFocus={event => event.target.select()}
        onChange={event => { setDraft(event.target.value); setInvalid(false); }}
        onKeyDown={event => {
          if (event.key === "Escape") { event.preventDefault(); setDraft(ticker); setInvalid(false); }
        }}/>
      <button type="submit" aria-label="Load option chain" title="Load option chain"><ArrowRight aria-hidden="true"/></button>
    </div>
    {invalid && <span className="pm-error" role="alert" id={messageId}>Enter a symbol like AAPL, SPY or BRK.B.</span>}
  </form>;
}

function readPin(ticker: string, side: OptionSide): Pin | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(pinKey(ticker, side)) ?? "null");
    if (value && typeof value === "object" && "symbol" in value && typeof value.symbol === "string"
      && "expiry" in value && typeof value.expiry === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.expiry)
      && "strike" in value && typeof value.strike === "number" && positive(value.strike)) {
      const expected = ticker.replace("-", "") + value.expiry.slice(2).replaceAll("-", "") + (side === "call" ? "C" : "P")
        + String(Math.round(value.strike * 1000)).padStart(8, "0");
      if (value.symbol !== expected) return null;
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

function QuoteNotice({ chain }: { chain: OptionChain }) {
  const { ticker, quote_issue: issue } = chain;
  const etf = chain.asset_type === "ETF" || ticker === "QQQ" || ticker === "SPY";
  const nasdaqChain = "https://www.nasdaq.com/market-activity/" + (etf ? "etf/" : "stocks/")
    + ticker.toLowerCase().replace("-", ".") + "/option-chain";
  return <div className="pm-quote-notice" role="status">
    <strong>No two-sided quotes for this expiration</strong>
    <a href={nasdaqChain} target="_blank" rel="noreferrer">View Nasdaq chain<ArrowUpRight size={13} aria-hidden="true"/></a>
    {issue && <p className="pm-provider-issue">{issue}</p>}
    {chain.quote_setup_required && <details className="pm-details pm-quote-setup"><summary>Connect delayed quotes</summary>
      <p><a href="https://www.optionsprofitcalculator.com/api-signup.html" target="_blank" rel="noreferrer">Options Profit Calculator Free<ArrowUpRight size={12} aria-hidden="true"/></a> requires email and card verification. Set <code>OPC_API_KEY</code> in the app’s <code>.env</code> file, then select Refresh.</p>
    </details>}
  </div>;
}

function QuoteTable({ chain, selected, onSelect }: {
  chain: OptionChain; selected?: string; onSelect: (symbol: string) => void;
}) {
  const { rows: quotes, ticker, side } = chain;
  const rows = useMemo(() => [...quotes].sort((a, b) => b.strike - a.strike), [quotes]);
  const scrollArea = useRef<HTMLDivElement>(null);
  const selectedRow = useRef<HTMLTableRowElement>(null);
  const showBid = rows.some(row => positive(row.bid));
  const showAsk = rows.some(row => positive(row.ask));
  useEffect(() => {
    const current = selectedRow.current;
    const list = scrollArea.current;
    if (!list || !current) return;
    const showSelection = () => {
      if (!current.offsetHeight) return;
      const header = list.querySelector("thead")?.offsetHeight ?? 0;
      const visible = list.clientHeight - header;
      const top = current.offsetTop - header;
      if (top >= list.scrollTop && top + current.offsetHeight <= list.scrollTop + visible) return;
      // Start on a whole row so the sticky header doesn't obscure the first quote.
      const before = Math.floor(visible / current.offsetHeight / 2);
      list.scrollTop = Math.max(0, top - before * current.offsetHeight);
    };
    showSelection();
    const observer = new ResizeObserver(showSelection);
    observer.observe(list);
    return () => observer.disconnect();
  }, [selected]);
  return <>
    {!rows.some(twoSided) && <QuoteNotice chain={chain}/>}
    <div className="pm-table-scroll" ref={scrollArea}>
    <table className="pm-chain-table">
      <caption className="sr-only">{ticker} {side}s, descending strike. Select a strike to analyze its contract.</caption>
      <thead><tr><th>Strike</th>{showBid && <th>Bid</th>}{showAsk && <th>Ask</th>}<th>Last</th><th title="Contract implied volatility">IV</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.symbol} className={row.symbol === selected ? "pm-active" : ""} ref={row.symbol === selected ? selectedRow : undefined}>
        <th scope="row"><button type="button" onClick={() => onSelect(row.symbol)} aria-pressed={row.symbol === selected} aria-label={"Select $" + row.strike + " " + side}>
          {strikePrice(row.strike)}{row.symbol === selected && <Check aria-hidden="true"/>}
        </button></th>
        {showBid && <td>{money(row.bid)}</td>}{showAsk && <td>{money(row.ask)}</td>}<td>{money(row.last_price)}</td>
        <td>{positive(row.iv) ? ivText(row.iv) : positive(row.trade_iv_estimate)
          ? <span title="Estimated IV at last trade">{ivText(row.trade_iv_estimate)} <abbr aria-label="estimated at last trade">trade est.</abbr></span> : "—"}</td>
      </tr>)}</tbody>
    </table>
  </div></>;
}

function parseCost(text: string) {
  const value = Number(text);
  return /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text.trim()) && positive(value) && Number.isFinite(value * 100) ? value : null;
}

function StockBasis({ customCost, spot, onChange, maxLoss }: {
  customCost?: string; spot?: number | null; onChange: (value?: string) => void; maxLoss?: number;
}) {
  const id = useId();
  const invalid = customCost !== undefined && parseCost(customCost) === null;
  return <div className="pm-stock">
    <div className="pm-stock-fields">
      <label htmlFor={id}>Cost basis / share</label>
      <div className="pm-cost">
        <span aria-hidden="true">$</span>
        <input id={id} type="text" inputMode="decimal" autoComplete="off" spellCheck={false}
          value={customCost ?? (positive(spot) ? spot.toFixed(2) : "")} placeholder="Basis"
          aria-invalid={invalid} aria-describedby={invalid ? id + "-error" : undefined}
          onChange={event => onChange(event.target.value)}
          onFocus={event => event.currentTarget.select()}/>
      </div>
      <button type="button" className="pm-link" disabled={customCost === undefined || !positive(spot)}
        onClick={() => onChange()}>Use spot</button>
    </div>
    <div className="pm-stock-risk">
      <span>100 shares</span>
      <span>Max loss <strong>{money(maxLoss)}</strong></span>
    </div>
    {invalid && <span role="alert" className="pm-error" id={id + "-error"}>Enter a positive cost per share.</span>}
  </div>;
}

type MonitorProps = {
  side: OptionSide;
  symbol?: string;
  onSymbolChange?: (ticker: string) => void;
  onStrategy: (side: OptionSide) => void;
  vxn?: number | null;
  vix?: number | null;
};

export default function OptionsMonitor(props: MonitorProps) {
  const [localTicker, setLocalTicker] = useState(lastTicker);
  const ticker = props.symbol ?? localTicker;
  // Keep custom share prices in this view only, separate for each ticker.
  const [costs, setCosts] = useState<Record<string, string | undefined>>({});
  const select = props.symbol && props.onSymbolChange ? props.onSymbolChange : setLocalTicker;
  return <OptionWorkspace key={ticker + ":" + props.side} {...props} ticker={ticker} onSelect={select}
    customCost={costs[ticker]} onCostChange={value => setCosts(previous => ({ ...previous, [ticker]: value }))}/>;
}

type WorkspaceProps = MonitorProps & {
  ticker: string;
  onSelect: (ticker: string) => void;
  customCost?: string;
  onCostChange: (value: string | undefined) => void;
};

function OptionWorkspace({ ticker, onSelect, side, onStrategy, vxn, vix, customCost, onCostChange }: WorkspaceProps) {
  const cache = useTabCache();
  const covered = side === "call";
  const index = ticker === "QQQ" ? "VXN" : ticker === "SPY" ? "VIX" : null;
  const volatility = index === "VXN" ? vxn : vix;
  const chart = ticker === "QQQ" || ticker === "SPY" ? tradingViewChart(ticker.toLowerCase()) : tradingViewStockChart(ticker);
  const cboeChain = "https://www.cboe.com/data/quotes/" + ticker.replace("-", ".") + "/options";
  const today = todayEastern();
  const [pin, setPin] = useState<Pin | null>(() => readPin(ticker, side));
  const [expiry, setExpiry] = useState(() => pin && pin.expiry >= today ? pin.expiry : "");
  const [symbol, setSymbol] = useState<string | null>(pin?.symbol ?? null);
  const [data, setData] = useState<OptionChain | null>(() => cache.chain(ticker, side, expiry)?.data ?? null);
  const [loading, setLoading] = useState(!data);
  const [saved, setSaved] = useState(!!data);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const [fillChoice, setFillChoice] = useState("bid");
  const [pinWarning, setPinWarning] = useState("");
  const displayedExpiry = expiry || data?.expiry || "";

  function refresh() {
    setExpiry(displayedExpiry);
    setVersion(value => value + 1);
  }

  const loadedTicker = data?.rows.length ? data.ticker : null;
  useEffect(() => {
    if (loadedTicker) {
      try { localStorage.setItem(tickerKey, loadedTicker); } catch { /* Storage is optional. */ }
    }
  }, [loadedTicker]);

  useEffect(() => {
    let lastExpiry = cache.chain(ticker, side, expiry)?.data.expiry ?? null;
    setError("");
    return pollVisible(async (signal, background) => {
      const requested = expiry || (background && lastExpiry && lastExpiry >= todayEastern() ? lastExpiry : "");
      const manual = !background && version > 0;
      const hit = cache.chain(ticker, side, requested);
      if (!manual && hit && recentlyLoaded(hit.received)) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setData(hit?.data ?? null);
      setSaved(!!hit);
      // A fresh disk hit usually finishes in milliseconds. Only race slower provider
      // requests against the server's saved chain, and never let it replace a new quote.
      let pending = true;
      let preview: OptionChain | undefined;
      const timer = hit ? undefined : window.setTimeout(async () => {
        if (signal.aborted) return;
        try {
          const cached = await loadChain(side, ticker, requested, signal, "saved");
          if (signal.aborted || !pending || !cached.quote_cached || !cached.rows.length) return;
          preview = cached;
          setData(cached);
          setSaved(true);
        } catch { /* A matching recent chain may not exist. */ }
      }, 90);
      try {
        const result = await loadChain(side, ticker, requested, signal, manual ? "refresh" : "normal");
        if (signal.aborted) return;
        // Keep a matching prior chain on temporary failure, never a retired expiry.
        const prior = hit?.data ?? preview;
        if (!result.rows.length && prior?.expiry && (!result.expirations.length || result.expirations.includes(prior.expiry))) {
          throw new Error("No updated quotes.");
        }
        cache.remember(result, requested);
        lastExpiry = result.expiry;
        setData(result);
        setSaved(false);
        setSymbol(previous => selectStrike(result.rows, result.spot, previous, side)?.symbol ?? previous);
        setError("");
      } catch {
        if (signal.aborted) return;
        const fallback = cache.chain(ticker, side, requested)?.data ?? preview;
        setData(fallback ?? null);
        setSaved(!!fallback);
        setError(fallback ? "Refresh failed" : "The option chain is unavailable.");
      } finally {
        pending = false;
        window.clearTimeout(timer);
        if (!signal.aborted) setLoading(false);
      }
    });
  }, [cache, side, ticker, expiry, version]);

  const chain = data?.expiry && data.expiry >= today ? data : null;
  const contract = useMemo(() => chain ? selectStrike(chain.rows, chain.spot, symbol, side) : undefined, [chain, symbol, side]);
  const { strike, bid, ask } = contract ?? {};
  const spot = chain?.spot;
  const exp = chain?.expiry;
  const hasQuote = !!contract && twoSided(contract);
  const spread = hasQuote ? contract.ask - contract.bid : null;
  const midpoint = spread !== null && hasQuote ? contract.bid + spread / 2 : null;
  const eod = chain?.quote_kind === "end_of_day";
  const quoteDay = chain?.quote_date || (chain?.quote_as_of ? todayEastern(new Date(chain.quote_as_of)) : undefined);
  const session = eod ? quoteDay : undefined;
  const observation: Observation | undefined = hasQuote
    ? { kind: "bid", premium: contract.bid, iv: contract.iv, observedAt: chain?.quote_as_of ?? null, session }
    : positive(contract?.last_price) && contract.last_trade_at
      ? { kind: "last trade", premium: contract.last_price, iv: contract.trade_iv_estimate ?? null, observedAt: contract.last_trade_at }
      : undefined;
  const historical = observation?.kind === "last trade";
  const indicativePrice = hasQuote && fillChoice === "mid" ? midpoint : observation?.premium;
  const fill = positive(strike) && positive(indicativePrice) && (covered || indicativePrice <= strike) && chain?.dte != null
    ? indicativePrice : null;
  const cost = covered ? parseCost(customCost ?? spot?.toFixed(2) ?? "") : strike;
  const position = positive(strike) && fill !== null && positive(cost) ? expirationPosition(strike, fill, cost) : null;
  const breakeven = position?.breakeven ?? null;
  const cushion = positive(spot) && breakeven !== null ? 100 * (spot - breakeven) / spot : null;

  function selectExpiry(next: string, nextSymbol: string | null = null) {
    setExpiry(next);
    setVersion(0);
    selectContract(nextSymbol);
    if (next !== expiry) {
      const hit = cache.chain(ticker, side, next);
      setData(hit?.data ?? null);
      setSaved(!!hit);
      setLoading(!hit);
    }
  }
  function selectContract(next: string | null) {
    setSymbol(next);
    setFillChoice("bid");
  }
  function savePin(next: Pin | null) {
    try {
      if (next) localStorage.setItem(pinKey(ticker, side), JSON.stringify(next)); else localStorage.removeItem(pinKey(ticker, side));
      setPin(next); setPinWarning("");
    } catch { setPinWarning("This browser could not save the pinned contract."); }
  }

  const pinIsActive = !!pin && pin.symbol === contract?.symbol;
  const baseline = pin?.baseline;
  const newer = baseline?.session && observation?.session
    ? observation.session > baseline.session
    : baseline?.observedAt && observation?.observedAt && Date.parse(observation.observedAt) > Date.parse(baseline.observedAt);
  const premiumChange = pinIsActive && observation && baseline && observation.kind === baseline.kind && newer
    ? (observation.premium - baseline.premium) * 100 : null;
  const observed = chain?.quote_as_of ? formatDateTime(chain.quote_as_of) : quoteDay ? formatDate(quoteDay) : "";
  let bidAskLabel = observed ? "Provider bid / ask" : "";
  if (eod) bidAskLabel = "End-of-day bid / ask" + (session ? " · " + formatDate(session) : "");
  else if (quoteDay && quoteDay < today) bidAskLabel = "Prior-session bid / ask · " + observed;
  else if (chain?.quote_kind === "delayed") bidAskLabel = "Delayed bid / ask" + (observed ? " · " + observed : "");
  let status = !contract ? "" : historical ? "Historical last trade" : hasQuote ? bidAskLabel : "Quote unavailable";
  if (chain && contract && (saved || chain.quote_cached)) {
    const asOf = observed || formatDateTime(chain.fetched_at);
    if (historical) status = "Saved last trade · " + formatDateTime(contract.last_trade_at ?? undefined);
    else if (!hasQuote) status = "Saved chain · " + asOf;
    else if (eod || chain.quote_kind === "delayed" || (quoteDay && quoteDay < today)) {
      status = "Saved · " + bidAskLabel + (observed ? "" : " · " + asOf);
    }
    else status = "Saved bid / ask · " + asOf;
    if (error) status = error + " · " + status;
  }
  const availableExpirations = data?.expirations ?? [];
  const expiryOptions = availableExpirations.map(day => {
    const days = daysToExpiration(day, today);
    const label = formatDate(day, today);
    return { value: day, label: days === null ? label + " · expired" : label + " (" + days + "d)", disabled: days === null };
  });
  if (expiry && !availableExpirations.includes(expiry)) expiryOptions.unshift({ value: expiry, label: formatDate(expiry, today) + " · unavailable", disabled: true });

  return <main className="pm-page">
    <header className="pm-header">
      <div className="pm-title">
        <h1>Options</h1>
        <TickerSearch ticker={ticker} onSelect={onSelect}/>
        <div className="pm-strategies" role="group" aria-label="Strategy">
          <button type="button" aria-pressed={!covered} onClick={() => onStrategy("put")}>Cash-secured put</button>
          <button type="button" aria-pressed={covered} onClick={() => onStrategy("call")}>Covered call</button>
        </div>
      </div>
      <div className="pm-market">
        <div><span><a href={chart} target="_blank" rel="noreferrer" aria-label={"View " + ticker + " on TradingView"}>{ticker} share price<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{money(data?.spot)}</strong></div>
        {index && <div><span><a href={tradingViewChart(index.toLowerCase())} target="_blank" rel="noreferrer" aria-label={"View " + index + " on TradingView"}>{index} · 30-day index volatility<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{positive(volatility) ? volatility.toFixed(2) : "—"}</strong></div>}
      </div>
    </header>
    <div className="pm-workspace">
      <section className="panel pm-chain" aria-label={"Choose a " + ticker + " " + side}>
        <div className="pm-chain-head">
          <Dropdown label="Expiration" value={displayedExpiry} options={expiryOptions} onChange={selectExpiry}/>
          <button className="pm-secondary" type="button" disabled={loading} onClick={refresh}><RefreshCw aria-hidden="true"/>Refresh</button>
        </div>
        {loading && !data ? <p className="pm-empty" role="status">Loading {ticker} option chain…</p>
          : chain?.rows.length ? <QuoteTable chain={chain} selected={contract?.symbol} onSelect={selectContract}/>
          : <div className="pm-empty" role="status"><h3>{error || "No contracts available"}</h3>
            {data?.quote_issue && <p>{data.quote_issue}</p>}
            {expiry && <button type="button" className="pm-secondary" onClick={() => selectExpiry("")}>Load default expiration</button>}
          </div>}
        <a className="pm-chain-source" href={cboeChain} target="_blank" rel="noreferrer">
          View Cboe chain<ArrowUpRight size={12} aria-hidden="true"/>
        </a>
        {pin && <div className="pm-saved" aria-label="Pinned contract"><div><strong>Pinned {ticker} {strikePrice(pin.strike)} {side} · {formatDate(pin.expiry)}</strong>
          {baseline && <span>Pinned {baseline.kind} {money(baseline.premium)} / share{positive(baseline.iv) ? " · " + (baseline.kind === "last trade" ? "est. IV " : "IV ") + ivText(baseline.iv) : ""}{baseline.session ? " · " + formatDate(baseline.session) + " close" : ""}</span>}
          {premiumChange !== null && <span className="pm-pin-change">Premium change {signed(premiumChange)} / contract</span>}
          </div>
          {pin.expiry >= today && !pinIsActive && <button type="button" className="pm-link" onClick={() => selectExpiry(pin.expiry, pin.symbol)}>Open</button>}
          <button type="button" className="pm-link" onClick={() => savePin(null)}>Remove</button></div>}
        {pinWarning && <p className="pm-error" role="status">{pinWarning}</p>}
      </section>
      <section className="panel pm-analysis" aria-label="Contract analysis">
        <div className="pm-contract">
          <div className="pm-contract-head">
            <div>
              <h2>{positive(strike) ? ticker + " " + strikePrice(strike) + " " + side : "Select a contract"}</h2>
              {status && <span className="pm-quote-status">{status}</span>}
            </div>
            {contract && exp && <button type="button" className="pm-secondary" aria-pressed={pinIsActive}
              onClick={() => savePin(pinIsActive ? null : { expiry: exp, symbol: contract.symbol, strike: contract.strike, baseline: observation })}><Bookmark aria-hidden="true"/>{pinIsActive ? "Pinned" : "Pin contract"}</button>}
          </div>
          {covered && contract && <StockBasis customCost={customCost} spot={spot} onChange={onCostChange}
            maxLoss={position?.maxLoss}/>}
          <dl className="pm-metrics">
            <div>
              <dt>{historical ? "Scenario credit" : "Gross credit"}</dt>
              <dd>{money(fill === null ? null : fill * 100)}</dd>
              {positive(fill) && positive(cost) && <small>{(100 * fill / cost).toFixed(2)}% of {covered ? "share cost" : "reserved cash"}</small>}
            </div>
            {covered ? <div>
              <dt>{position && position.bestPnl < 0 ? "Best P&L at expiry" : "Max profit"}</dt>
              <dd>{money(position?.bestPnl)}</dd>
              {position && positive(strike) && <small>At {strikePrice(strike)} or higher</small>}
            </div> : <div><dt>Cash for 100 shares</dt><dd>{money(positive(strike) ? strike * 100 : null, 0)}</dd></div>}
            <div>
              <dt>Break-even at expiry</dt>
              <dd>{position && breakeven === null ? "None" : money(breakeven)}</dd>
              {cushion !== null && <small>{Math.abs(cushion).toFixed(2)}% {cushion >= 0 ? "below" : "above"} spot</small>}
              {position && breakeven === null && <small>{position.bestPnl < 0 ? "Loss at every price" : "Credit exceeds cost"}</small>}
            </div>
          </dl>
          {(positive(bid) || positive(ask)) && <div className="pm-quote-strip">
            <dl className="pm-selected-quote" aria-label="Selected contract quote">
              <div><dt>Bid / share</dt><dd>{money(bid)}</dd></div>
              <div><dt>Ask / share</dt><dd>{money(ask)}</dd></div>
              {spread !== null && positive(midpoint) && <div><dt>Spread / share</dt><dd>{money(spread)} <small>{(100 * spread / midpoint).toFixed(1)}% of mid</small></dd></div>}
            </dl>
            {hasQuote && <Dropdown inline label="Assumed fill" value={fillChoice} onChange={setFillChoice}
              options={[{ value: "bid", label: "Bid" }, { value: "mid", label: "Midpoint" }]}/>}
          </div>}
        </div>
        {positive(spot) && positive(strike) && position &&
          <Payoff key={contract?.symbol} ticker={ticker} spot={spot} strike={strike} breakeven={breakeven} pnlAt={position.pnlAt}/>}
      </section>
    </div>
  </main>;
}
