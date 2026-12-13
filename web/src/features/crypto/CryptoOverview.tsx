import { useState } from "react";
import { Bitcoin, RefreshCw } from "lucide-react";
import { drawdownLabel } from "../../charts/drawdown";
import { formatDate, money } from "../../lib/format";
import { changeLabel, sentimentLabel } from "../../lib/market";
import { useCrypto } from "./useCrypto";
import FullHistory from "../../charts/FullHistory";
import SentimentScale from "../../charts/SentimentScale";
import { Sparkline } from "../../charts/MarketHistory";
import "./CryptoOverview.css";

type Focus = "btc" | "btc_drawdown" | "btc_ath" | "crypto_fear_greed";
type Props = { revision: number; onRefresh: () => void };

export default function CryptoOverview({ revision, onRefresh }: Props) {
  const [focus, setFocus] = useState<Focus>("btc");
  const { preview: bitcoin, loading: loadingPrice } = useCrypto("btc", revision);
  const { preview: fearGreed, loading: loadingScore } = useCrypto("crypto_fear_greed", revision);
  const btc = bitcoin?.series;
  const price = btc?.value;
  const change = btc?.change_pct;
  const sentiment = fearGreed?.series;
  const score = sentiment?.value;
  const day = sentiment?.as_of;
  const utcToday = new Date().toISOString().slice(0, 10);
  const showScore = focus === "crypto_fear_greed";
  const selected = showScore ? sentiment : btc;
  const loading = loadingPrice || loadingScore;

  return <main className="market-shell">
    <header className="market-title-row">
      <h1>Crypto overview</h1>
      <button className="market-refresh" type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh crypto data">
        <RefreshCw size={15} aria-hidden="true"/><span>{loading ? "Updating…" : "Refresh"}</span>
      </button>
    </header>
    <div className="panel crypto-layout">
      <section className="crypto-highlights" aria-label="Crypto indicators">
        <button type="button" className="market-highlight bitcoin-quote" aria-pressed={focus === "btc"}
          disabled={!btc?.history.length} onClick={() => setFocus("btc")}>
          <span className="highlight-label"><Bitcoin size={15} aria-hidden="true"/>Bitcoin · BTC/USD</span>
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
        {([["btc_drawdown", "52W", bitcoin?.high_52w], ["btc_ath", "all-time", bitcoin?.high_all]] as const)
          .map(([id, label, peak]) => {
            const value = price != null && peak ? drawdownLabel((price - peak) / peak * 100) : null;
            return <button key={id} type="button" className="market-highlight bitcoin-drawdown"
              aria-pressed={focus === id} disabled={value == null} onClick={() => setFocus(id)}>
              <span className="highlight-label">BTC vs {label} high</span>
              <strong className="highlight-value">{value ?? "—"}</strong>
              {peak != null && <span className="highlight-meta">{money(peak)}</span>}
            </button>;
          })}
      </section>
      {selected?.history.length ?
        <FullHistory key={selected.id} id={selected.id} focus={focus} crypto={selected}
          snapshot={[selected.as_of, selected.source].join("/")} revision={revision}/> :
        <section className="market-panel market-history market-wait" role="status">
          <h2>{showScore ? "Crypto Fear & Greed" : "Bitcoin · BTC/USD"}</h2>
          <p>{(showScore ? loadingScore : loadingPrice) ? "Loading history…" : "Data unavailable. Refresh to retry."}</p>
        </section>}
    </div>
  </main>;
}
