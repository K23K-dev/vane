import { useState } from "react";
import { drawdownLabel } from "../../charts/drawdown";
import FullHistory, { LoadingHistory } from "../../charts/FullHistory";
import { Sparkline } from "../../charts/MarketHistory";
import { formatDate, money } from "../../lib/format";
import { changeLabel, sentimentLabel } from "../../lib/market";
import { SentimentGauge } from "./MarketHighlights";
import type { useCrypto } from "./useCrypto";
import "./CryptoPanel.css";

type Focus = "btc" | "btc_drawdown" | "crypto_fear_greed";
type Props = { bitcoin: ReturnType<typeof useCrypto>; sentiment: ReturnType<typeof useCrypto>; revision?: number };

export default function CryptoPanel({bitcoin, sentiment, revision}: Props) {
  const [focus, setFocus] = useState<Focus>("btc");
  const btc = bitcoin.preview?.series;
  const price = btc?.value;
  const change = btc?.change_pct;
  const peak = bitcoin.preview?.high_all;
  const drawdown = price != null && peak ? (price - peak) / peak * 100 : null;
  const fear = sentiment.preview?.series;
  const score = fear?.value;
  const day = fear?.as_of;
  const utcToday = new Date().toISOString().slice(0, 10);
  const showScore = focus === "crypto_fear_greed";
  const selected = showScore ? fear : btc;
  const loadingPrice = bitcoin.loading && !btc;
  const loadingScore = sentiment.loading && !fear;
  const stale = [bitcoin.failed && btc && "Bitcoin", sentiment.failed && fear && "Fear & Greed"].filter(Boolean);

  return <div className="crypto-overview">
    {stale.length > 0 && <p className="chart-notice" role="status">
      Refresh failed. Showing previous {stale.join(" and ")} data.
    </p>}
    <section className="market-highlights" aria-label="Crypto indicators">
      <button type="button" className="market-highlight market-sentiment" title={fear?.source}
        aria-pressed={showScore} aria-busy={loadingScore} disabled={score == null} onClick={() => setFocus("crypto_fear_greed")}>
        <span className="highlight-label">Crypto Fear &amp; Greed</span>
        <span className="highlight-value">
          <strong>{loadingScore ? <span className="skeleton"/> : score ?? "—"}</strong>
          {score != null && <span className="sentiment-rating" data-rating={fear?.rating}>
            {sentimentLabel(fear?.rating)}
          </span>}
        </span>
        {score != null && fear && <>
          <span className="highlight-meta">{day && day < utcToday ? "As of " + formatDate(day, utcToday) : changeLabel(fear)}</span>
          <SentimentGauge score={score}/>
        </>}
      </button>
      <button type="button" className="market-highlight bitcoin-quote" aria-pressed={focus === "btc"}
        aria-busy={loadingPrice} disabled={!btc?.history.length} onClick={() => setFocus("btc")}>
        <span className="highlight-label">Bitcoin · BTC/USD</span>
        <strong className="highlight-value">{loadingPrice ? <span className="skeleton"/> : price == null ? "—" : money(price)}</strong>
        {!loadingPrice && <span className="highlight-meta">24h {btc && change != null
          ? <b className={change < 0 ? "market-down" : change > 0 ? "market-up" : undefined}>{changeLabel(btc)}</b> : "—"}</span>}
        {btc && price != null && <Sparkline points={btc.history}/>}
      </button>
      <button type="button" className="market-highlight bitcoin-drawdown"
        aria-pressed={focus === "btc_drawdown"} aria-busy={loadingPrice} disabled={drawdown == null} onClick={() => setFocus("btc_drawdown")}>
        <span className="highlight-label">BTC drawdown</span>
        <strong className="highlight-value">{loadingPrice ? <span className="skeleton"/> : drawdown == null ? "—" : drawdownLabel(drawdown)}</strong>
        {peak != null && <span className="highlight-meta">ATH <b>{money(peak)}</b></span>}
        {drawdown != null && <span className="bitcoin-drawdown-bar" aria-hidden="true">
          <span style={{width: -drawdown + "%"}}/>
        </span>}
      </button>
    </section>
    {selected?.history.length ?
      <FullHistory key={selected.id} id={selected.id} focus={focus} crypto={selected}
        snapshot={[selected.as_of, selected.source].join("/")} revision={revision}/> :
      (showScore ? loadingScore : loadingPrice) ? <LoadingHistory focus={focus}/> :
      <section className="market-panel market-history market-wait" role="status">
        <h2>{showScore ? "Crypto Fear & Greed" : "Bitcoin · BTC/USD"}</h2>
        <p>Data unavailable. Refresh to retry.</p>
      </section>}
  </div>;
}
