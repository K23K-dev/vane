import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Bookmark, Check, RefreshCw } from "lucide-react";
import { formatDate, formatDateTime, money, signed, todayEastern } from "../../lib/format";
import { normalizeTicker } from "../../lib/ticker";
import { readLocal, readLocalJson, saveLocal, storageKeys } from "../../lib/storage";
import { tradingViewChart, tradingViewStockChart } from "../../lib/tradingView";
import Payoff from "./Payoff";
import ChainInsights from "./ChainInsights";
import Dropdown from "../../components/Dropdown";
import { LoadingChart, LoadingRows } from "../../components/Loading";
import { TickerSearch } from "../../components/TickerInput";
import {
  daysToExpiration, expirationPosition, positive,
  strikePrice, twoSided, type OptionChain, type OptionSide,
} from "./options";
import { useOptionChain } from "./useOptionChain";
import "./OptionsMonitor.css";

type Observation = { kind: "bid" | "last trade"; premium: number; iv: number | null; observedAt: string | null; session?: string };
type Pin = { symbol: string; expiry: string; strike: number; baseline?: Observation };
const ivText = (iv: number) => (iv * 100).toFixed(1) + "%";
function lastTicker() {
  return normalizeTicker(readLocal(storageKeys.optionTicker) ?? "") || "QQQ";
}

function readPin(ticker: string, side: OptionSide): Pin | null {
  const value = readLocalJson(storageKeys.optionPin(ticker, side)) as Partial<Pin> | null;
  if (typeof value?.expiry !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value.expiry) || !positive(value.strike)) return null;
  const expected = ticker.replace("-", "") + value.expiry.slice(2).replaceAll("-", "") + (side === "call" ? "C" : "P")
    + String(Math.round(value.strike * 1000)).padStart(8, "0");
  if (value.symbol !== expected) return null;
  const pin: Pin = { symbol: value.symbol, expiry: value.expiry, strike: value.strike };
  const stored = value.baseline;
  if (stored && (stored.kind === "bid" || stored.kind === "last trade") && positive(stored.premium)) {
    pin.baseline = {
      kind: stored.kind, premium: stored.premium, iv: positive(stored.iv) ? stored.iv : null,
      observedAt: typeof stored.observedAt === "string" && Number.isFinite(Date.parse(stored.observedAt)) ? stored.observedAt : null,
      session: typeof stored.session === "string" && /^\d{4}-\d{2}-\d{2}$/.test(stored.session) ? stored.session : undefined,
    };
  }
  return pin;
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
  return <div className="pm-table-scroll" ref={scrollArea}>
    <table className="pm-chain-table">
      <caption className="sr-only">{ticker} {side}s, descending strike. Select a strike to analyze its contract.</caption>
      <thead><tr><th>Strike</th>{showBid && <th>Bid</th>}{showAsk && <th>Ask</th>}<th>Last</th><th title="Contract implied volatility">IV</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.symbol} onClick={() => onSelect(row.symbol)} className={row.symbol === selected ? "pm-active" : ""} ref={row.symbol === selected ? selectedRow : undefined}>
        <th scope="row"><button type="button" aria-pressed={row.symbol === selected} aria-label={"Select $" + row.strike + " " + side}>
          {strikePrice(row.strike)}{row.symbol === selected && <Check aria-hidden="true"/>}
        </button></th>
        {showBid && <td>{money(row.bid)}</td>}{showAsk && <td>{money(row.ask)}</td>}<td>{money(row.last_price)}</td>
        <td>{positive(row.iv) ? ivText(row.iv) : positive(row.trade_iv_estimate)
          ? <span title="Estimated IV at last trade">{ivText(row.trade_iv_estimate)} <abbr aria-label="estimated at last trade">trade est.</abbr></span> : "—"}</td>
      </tr>)}</tbody>
    </table>
  </div>;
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
  const covered = side === "call";
  const index = ticker === "QQQ" ? "VXN" : ticker === "SPY" ? "VIX" : null;
  const volatility = index === "VXN" ? vxn : vix;
  const chart = index ? tradingViewChart(ticker.toLowerCase()) : tradingViewStockChart(ticker);
  const cboeChain = "https://www.cboe.com/data/quotes/" + ticker.replace("-", ".") + "/options";
  const [pin, setPin] = useState<Pin | null>(() => readPin(ticker, side));
  const quotes = useOptionChain(ticker, side, pin);
  const { today, data, chain, contract, expiry, displayedExpiry, loading, error, refresh } = quotes;
  const [fillChoice, setFillChoice] = useState("bid");
  const [pinWarning, setPinWarning] = useState("");
  const waitingForChain = loading && !data;
  const placeholder = waitingForChain ? <span className="skeleton" aria-hidden="true"/> : null;

  const loadedTicker = data?.rows.length ? data.ticker : null;
  useEffect(() => {
    if (loadedTicker) saveLocal(storageKeys.optionTicker, loadedTicker);
  }, [loadedTicker]);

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
  const indicativePrice = midpoint != null && fillChoice === "mid" ? midpoint : observation?.premium;
  const fill = positive(strike) && positive(indicativePrice) && (covered || indicativePrice <= strike)
    ? indicativePrice : null;
  const cost = covered ? parseCost(customCost ?? spot?.toFixed(2) ?? "") : strike;
  const position = positive(strike) && fill !== null && positive(cost) ? expirationPosition(strike, fill, cost) : null;
  const breakeven = position?.breakeven ?? null;
  const cushion = positive(spot) && breakeven !== null ? 100 * (spot - breakeven) / spot : null;

  function selectExpiry(next: string, nextSymbol: string | null = null) {
    quotes.selectExpiry(next, nextSymbol);
    setFillChoice("bid");
  }
  function selectContract(next: string) {
    quotes.selectContract(next);
    setFillChoice("bid");
  }
  function savePin(next: Pin | null) {
    if (!saveLocal(storageKeys.optionPin(ticker, side), next)) {
      setPinWarning("This browser could not save the pinned contract.");
      return;
    }
    if (next) quotes.selectContract(next.symbol);
    else if (!contract && quotes.symbol === pin?.symbol) quotes.selectContract(null);
    setPin(next);
    setPinWarning("");
  }

  const pinIsActive = !!pin && pin.symbol === contract?.symbol;
  const pinUnavailable = pin && pin.expiry >= today && (
    (chain?.expiry === pin.expiry && !chain.rows.some(row => row.symbol === pin.symbol)) ||
    (!!data?.expirations.length && !data.expirations.includes(pin.expiry))
  );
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
  if (chain?.quote_cached && contract) {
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
  if (waitingForChain) {
    expiryOptions.push({ value: expiry, label: expiry ? formatDate(expiry, today) : "Loading…", disabled: true });
  } else if (expiry && !availableExpirations.includes(expiry)) {
    expiryOptions.unshift({ value: expiry, label: formatDate(expiry, today) + " · unavailable", disabled: true });
  }

  return <main className="pm-page">
    <header className="pm-header">
      <div className="pm-title">
        <h1>Options</h1>
        <TickerSearch ticker={ticker} onSelect={onSelect} label="Find an option chain" action="Load option chain"/>
      </div>
      <div className="pm-market">
        <div><span><a href={chart} target="_blank" rel="noreferrer" aria-label={"View " + ticker + " on TradingView"}>{ticker} share price<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{money(data?.spot)}</strong></div>
        {index && <div><span><a href={tradingViewChart(index.toLowerCase())} target="_blank" rel="noreferrer" aria-label={"View " + index + " on TradingView"}>{index} · 30-day index volatility<ArrowUpRight size={12} aria-hidden="true"/></a></span><strong>{positive(volatility) ? volatility.toFixed(2) : "—"}</strong></div>}
      </div>
    </header>
    <div className="pm-workspace">
      <section className="panel pm-chain" aria-label={"Choose a " + ticker + " " + side}>
        <div className="pm-strategies" role="group" aria-label="Strategy">
          <button type="button" aria-pressed={!covered} onClick={() => onStrategy("put")}>Cash-secured put</button>
          <button type="button" aria-pressed={covered} onClick={() => onStrategy("call")}>Covered call</button>
        </div>
        <div className="pm-chain-head">
          <Dropdown label="Expiration" value={displayedExpiry} options={expiryOptions} onChange={selectExpiry}/>
          <button className="pm-secondary" type="button" disabled={loading} onClick={refresh} aria-label="Refresh">
            <RefreshCw aria-hidden="true"/><span>Refresh</span>
          </button>
        </div>
        {waitingForChain ? <div className="pm-table-scroll pm-chain-loading">
          <LoadingRows label={`Loading ${ticker} option chain…`} rows={14}/>
        </div>
          : chain?.rows.length ? <QuoteTable chain={chain} selected={contract?.symbol} onSelect={selectContract}/>
          : <div className="pm-empty" role="status"><h3>{error || "No contracts available"}</h3>
            {data?.quote_issue && <p>{data.quote_issue}</p>}
            {expiry && <button type="button" className="pm-secondary" onClick={() => selectExpiry("")}>Load default expiration</button>}
          </div>}
        <a className="pm-chain-source" href={cboeChain} target="_blank" rel="noreferrer">
          View Cboe chain<ArrowUpRight size={12} aria-hidden="true"/>
        </a>
        {chain?.quote_issue && chain.rows.length > 0 && !chain.rows.some(twoSided) &&
          <p className="pm-error" role="status">{chain.quote_issue}</p>}
        {pin && <div className="pm-saved" aria-label="Pinned contract"><div><strong>Pinned {ticker} {strikePrice(pin.strike)} {side} · {formatDate(pin.expiry)}</strong>
          {baseline && <span>Pinned {baseline.kind} {money(baseline.premium)} / share{positive(baseline.iv) ? " · " + (baseline.kind === "last trade" ? "est. IV " : "IV ") + ivText(baseline.iv) : ""}{baseline.session ? " · " + formatDate(baseline.session) + " close" : ""}</span>}
          {premiumChange !== null && <span className="pm-pin-change">Premium change {signed(premiumChange)} / contract</span>}
          </div>
          {pinUnavailable ? <span role="status">Pinned strike unavailable in this chain.</span>
            : pin.expiry >= today && !pinIsActive && <button type="button" className="pm-link" onClick={() => selectExpiry(pin.expiry, pin.symbol)}>Open</button>}
          <button type="button" className="pm-link" onClick={() => savePin(null)}>Remove</button></div>}
        {pinWarning && <p className="pm-error" role="status">{pinWarning}</p>}
      </section>
      <section className="pm-analysis" aria-label="Contract analysis">
        <div className="panel">
          <div className="pm-contract-head">
            <div>
              {placeholder ?? <h2>{positive(strike) ? ticker + " " + strikePrice(strike) + " " + side : "Select a contract"}</h2>}
              {!!chain?.rows.length && !contract && quotes.symbol && quotes.symbol !== pin?.symbol &&
                <span className="pm-quote-status" role="status">Selected strike unavailable. Choose another strike or refresh.</span>}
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
              <dd>{placeholder ?? money(fill === null ? null : fill * 100)}</dd>
              {fill !== null && positive(cost) && <small>{(100 * fill / cost).toFixed(2)}% of {covered ? "share cost" : "reserved cash"}</small>}
            </div>
            {covered ? <div>
              <dt>{position && position.bestPnl < 0 ? "Best P&L at expiry" : "Max profit"}</dt>
              <dd>{placeholder ?? money(position?.bestPnl)}</dd>
              {position && positive(strike) && <small>At {strikePrice(strike)} or higher</small>}
            </div> : <div><dt>Cash for 100 shares</dt><dd>{placeholder ?? money(positive(strike) ? strike * 100 : null, 0)}</dd></div>}
            <div>
              <dt>Break-even at expiry</dt>
              <dd>{placeholder ?? (position && breakeven === null ? "None" : money(breakeven))}</dd>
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
        {waitingForChain ? <div className="panel"><LoadingChart label="Loading expiration payoff…"/></div>
          : positive(spot) && positive(strike) && position &&
          <Payoff key={contract?.symbol} ticker={ticker} spot={spot} strike={strike} breakeven={breakeven} pnlAt={position.pnlAt}/>}
      </section>
    </div>
    {chain?.analytics?.strikes.length && exp && positive(spot) && positive(strike) ?
      <ChainInsights key={exp} analytics={chain.analytics} spot={spot} expiry={exp} strike={strike}/> : null}
  </main>;
}
