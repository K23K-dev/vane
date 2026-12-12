import { drawdownLabel, type Drawdown } from "../lib/drawdown";
import { formatDate, money } from "../lib/format";
import { changeLabel, sentimentLabel, type Indicator } from "../lib/market";
import { Sparkline } from "./MarketHistory";

type Props = {
  sentiment?: Indicator;
  spy?: Drawdown;
  qqq?: Drawdown;
  marketDate: string;
  today: string;
  focus: string;
  onFocusChange: (id: string) => void;
};

function SentimentScale({ score }: { score: number }) {
  return <span className="sentiment-scale" aria-hidden="true">
    <i/><i/><i/><i/><i/>
    <b style={{ left: score + "%" }}/>
  </span>;
}

export default function MarketHighlights({ sentiment, spy, qqq, marketDate, today, focus, onFocusChange }: Props) {
  const score = sentiment?.value;
  const day = sentiment?.as_of;
  const lagging = day && (day < marketDate || Date.parse(today) - Date.parse(day) > 4 * 86_400_000);
  const rating = sentimentLabel(sentiment?.rating);
  return <section className="market-highlights" aria-label="Sentiment and drawdowns">
    <button type="button" className="market-highlight market-sentiment"
      aria-pressed={focus === "fear_greed"} disabled={score == null}
      onClick={() => onFocusChange("fear_greed")}>
      <span className="highlight-label">CNN Fear &amp; Greed</span>
      <span className="highlight-value">
        <strong>{score == null ? "—" : score.toFixed(1)}</strong>
        {score != null && <span className="sentiment-rating" data-rating={sentiment?.rating}>{rating}</span>}
      </span>
      {score != null && sentiment && <>
        <span className="highlight-meta">{lagging ? "As of " + formatDate(day, today) : changeLabel(sentiment)}</span>
        <SentimentScale score={score}/>
      </>}
    </button>
    {([["SPY", spy], ["QQQ", qqq]] as const).map(([ticker, series]) => {
      const current = series?.history.at(-1);
      return <button key={ticker} type="button" className="market-highlight market-drawdown"
        aria-pressed={focus === series?.id} disabled={!current}
        onClick={() => series && onFocusChange(series.id)}>
        <span className="highlight-label">{ticker} drawdown</span>
        <strong className="highlight-value">{current ? drawdownLabel(current.value) : "—"}</strong>
        {current && series && <>
          <span className="highlight-meta">52W high <b>{money(current.peak)}</b></span>
          <Sparkline points={series.history} drawdown/>
        </>}
      </button>;
    })}
  </section>;
}
