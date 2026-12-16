import { useState } from "react";
import { Bitcoin, ChevronDown } from "lucide-react";
import { drawdownLabel } from "../../charts/drawdown";
import { formatDate, money } from "../../lib/format";
import { changeLabel, sentimentLabel } from "../../lib/market";
import { useCrypto } from "./useCrypto";
import FullHistory from "../../charts/FullHistory";
import SentimentScale from "../../charts/SentimentScale";
import { Sparkline } from "../../charts/MarketHistory";
import "./CryptoPanel.css";

type Focus = "btc" | "btc_drawdown" | "crypto_fear_greed";
type Props = { open: boolean; onToggle: () => void; revision?: number };

export default function CryptoPanel({ open, onToggle, revision }: Props) {
  const [focus, setFocus] = useState<Focus>("btc");
  const { preview: bitcoin, loading: loadingPrice, failed: priceFailed } = useCrypto("btc", open, revision);
  const { preview: fearGreed, loading: loadingScore, failed: scoreFailed } = useCrypto("crypto_fear_greed", open, revision);
  const btc = bitcoin?.series;
  const price = btc?.value;
  const change = btc?.change_pct;
  const peak = bitcoin?.high_all;
  const drawdown = price != null && peak ? drawdownLabel((price - peak) / peak * 100) : null;
  const sentiment = fearGreed?.series;
  const score = sentiment?.value;
  const day = sentiment?.as_of;
  const utcToday = new Date().toISOString().slice(0, 10);
  const showScore = focus === "crypto_fear_greed";
  const selected = showScore ? sentiment : btc;

  return <>
    <div className="market-panel market-crypto">
      <button type="button" className="crypto-toggle" aria-expanded={open} onClick={onToggle}>
        <Bitcoin size={17} aria-hidden="true"/>Crypto
        <span>Bitcoin · Fear &amp; Greed</span><ChevronDown size={15} aria-hidden="true"/>
      </button>
      {open && ((priceFailed && btc) || (scoreFailed && sentiment)) && <p className="chart-notice" role="status">
        Refresh failed. Showing previous {[priceFailed && btc && "Bitcoin", scoreFailed && sentiment && "Fear & Greed"].filter(Boolean).join(" and ")} data.
      </p>}
      {open && <section className="crypto-highlights" aria-label="Crypto indicators">
        <button type="button" className="market-highlight bitcoin-quote" aria-pressed={focus === "btc"}
          disabled={!btc?.history.length} onClick={() => setFocus("btc")}>
          <span className="highlight-label">Bitcoin · BTC/USD</span>
          <strong className="highlight-value">{price == null ? "—" : money(price)}</strong>
          <span className="highlight-meta">24h {btc && change != null
            ? <b className={change < 0 ? "market-down" : change > 0 ? "market-up" : undefined}>{changeLabel(btc)}</b> : "—"}</span>
          {btc && price != null && <Sparkline points={btc.history}/>}
        </button>
        <button type="button" className="market-highlight crypto-sentiment"
          aria-pressed={focus === "crypto_fear_greed"} disabled={score == null}
          onClick={() => setFocus("crypto_fear_greed")}>
          <span className="highlight-label">Crypto Fear &amp; Greed</span>
          <span className="highlight-meta">Alternative.me</span>
          <span className="highlight-value">
            <strong>{score ?? "—"}</strong>
            {score != null && <span className="sentiment-rating" data-rating={sentiment?.rating}>
              {sentimentLabel(sentiment?.rating)}
            </span>}
          </span>
          {score != null && (day && day < utcToday
            ? <span className="crypto-lag">As of {formatDate(day, utcToday)}</span>
            : <SentimentScale score={score}/>)}
        </button>
        <button type="button" className="market-highlight bitcoin-drawdown"
          aria-pressed={focus === "btc_drawdown"} disabled={drawdown == null} onClick={() => setFocus("btc_drawdown")}>
          <span className="highlight-label">BTC vs all-time high</span>
          <strong className="highlight-value">{drawdown ?? "—"}</strong>
          {peak != null && <span className="highlight-meta">{money(peak)}</span>}
        </button>
      </section>}
    </div>
    {open && (selected?.history.length ?
      <FullHistory key={selected.id} id={selected.id} focus={focus} crypto={selected}
        snapshot={[selected.as_of, selected.source].join("/")} revision={revision}/> :
      <section className="market-panel market-history market-wait" role="status">
        <h2>{showScore ? "Crypto Fear & Greed" : "Bitcoin · BTC/USD"}</h2>
        <p>{(showScore ? loadingScore : loadingPrice) ? "Loading history…" : "Data unavailable. Refresh to retry."}</p>
      </section>)}
  </>;
}
