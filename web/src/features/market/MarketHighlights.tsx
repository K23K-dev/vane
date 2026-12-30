import { drawdownLabel, type Drawdown } from "../../charts/drawdown";
import { Sparkline } from "../../charts/MarketHistory";
import { formatDate, money } from "../../lib/format";
import { changeLabel, sentimentLabel, type Indicator } from "../../lib/market";
import "./MarketHighlights.css";

type Reading = {
  value: number;
  peak: number;
  peakDate?: string | null;
  values?: number[] | null;
};

type Selection = {
  focus: string;
  onFocusChange: (id: string) => void;
};

type Props = Selection & {
  spy?: Drawdown;
  qqq?: Drawdown;
  btc?: Reading;
  cnn?: Indicator;
  crypto?: Indicator;
  today: string;
  marketDate: string;
  cryptoDay: string;
  loading: boolean;
  loadingBtc: boolean;
  loadingCrypto: boolean;
};

function equityReading(series?: Drawdown): Reading | undefined {
  const current = series?.history.at(-1);
  if (!series || !current) return;
  // Match the summary's three months of trading sessions on full-history snapshots too.
  return {...current, values: series.history.slice(-63).map(point => point.value)};
}

function DrawdownReading({ ticker, reading, today, loading, focus, onFocusChange }: Selection & {
  ticker: "SPY" | "QQQ" | "BTC"; reading?: Reading; today: string; loading: boolean;
}) {
  const id = ticker.toLowerCase() + "_drawdown";
  return <button type="button" className="market-highlight drawdown-reading" disabled={!reading}
    aria-pressed={focus === id} aria-busy={loading} onClick={() => onFocusChange(id)}>
    <span className="highlight-label">{ticker} drawdown</span>
    <span className="highlight-value">
      <strong className={reading && reading.value < 0 ? "market-down" : undefined}>
        {loading ? <span className="skeleton"/> : reading ? drawdownLabel(reading.value) : "—"}
      </strong>
      {reading?.values && <Sparkline values={reading.values} markLatest/>}
    </span>
    <span className="highlight-peak">
      {reading && <>High {money(reading.peak)}{reading.peakDate &&
        <> · <time dateTime={reading.peakDate}>{formatDate(reading.peakDate, today)}</time></>}</>}
    </span>
  </button>;
}

function SentimentReading({ source, series, today, marketDate = today, loading, focus, onFocusChange }: Selection & {
  source: "CNN" | "Crypto"; series?: Indicator; today: string; marketDate?: string; loading: boolean;
}) {
  const crypto = source === "Crypto";
  const id = crypto ? "crypto_fear_greed" : "fear_greed";
  const score = series?.value;
  const day = series?.as_of;
  const lagging = day && (day < marketDate || Date.parse(today) - Date.parse(day) > 4 * 86_400_000);
  const detail = lagging
    ? <><span className="sr-only">As of </span><time dateTime={day}>{formatDate(day, today)}</time></>
    : series?.change != null && <>{changeLabel(series)}{crypto && <span className="sentiment-window"> in 24h</span>}</>;
  return <button type="button" className="market-highlight sentiment-reading" title={series?.source}
    disabled={score == null} aria-pressed={focus === id} aria-busy={loading} onClick={() => onFocusChange(id)}>
    <span className="highlight-label">
      <span className="sr-only">{source} </span>Fear &amp; Greed
      {score != null && (!crypto || detail) && <small>
        <span aria-hidden="true"> · {!crypto && "CNN"}{!crypto && detail && ", "}</span>{detail}
      </small>}
    </span>
    <span className="highlight-value">
      <strong>{loading ? <span className="skeleton"/> : (crypto ? score : score?.toFixed(1)) ?? "—"}</strong>
      {score != null && <span data-rating={series?.rating}>{sentimentLabel(series?.rating)}</span>}
    </span>
    {score != null && <span className="sentiment-scale" aria-hidden="true">
      <i style={{left: Math.max(0, Math.min(100, score)) + "%"}}/>
    </span>}
  </button>;
}

export default function MarketHighlights({ spy, qqq, btc, cnn, crypto, today, marketDate, cryptoDay,
  loading, loadingBtc, loadingCrypto, ...selection }: Props) {
  return <>
    <section className="market-highlights stock-highlights" aria-labelledby="stocks-heading">
      <h2 id="stocks-heading">U.S. stocks</h2>
      <div className="highlight-group">
        <DrawdownReading ticker="SPY" reading={equityReading(spy)} today={today} loading={loading} {...selection}/>
        <DrawdownReading ticker="QQQ" reading={equityReading(qqq)} today={today} loading={loading} {...selection}/>
        <SentimentReading source="CNN" series={cnn} today={today} marketDate={marketDate} loading={loading} {...selection}/>
      </div>
    </section>
    <section className="market-highlights crypto-highlights" aria-labelledby="crypto-heading">
      <h2 id="crypto-heading">Crypto</h2>
      <div className="highlight-group">
        <DrawdownReading ticker="BTC" reading={btc} today={cryptoDay} loading={loadingBtc} {...selection}/>
        <SentimentReading source="Crypto" series={crypto} today={cryptoDay} loading={loadingCrypto} {...selection}/>
      </div>
    </section>
  </>;
}
