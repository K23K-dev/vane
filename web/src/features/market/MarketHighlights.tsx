import { drawdownLabel, type Drawdown } from "../../charts/drawdown";
import { formatDate, money } from "../../lib/format";
import { changeLabel, sentimentLabel, type Indicator } from "../../lib/market";
import { Sparkline } from "../../charts/MarketHistory";

type Props = {
  loading: boolean;
  sentiment?: Indicator;
  spy?: Drawdown;
  qqq?: Drawdown;
  marketDate: string;
  today: string;
  focus: string;
  onFocusChange: (id: string) => void;
};

export function SentimentGauge({ score }: { score: number }) {
  const angle = Math.max(0, Math.min(100, score)) * 1.8;
  return <svg className="sentiment-gauge" viewBox="0 0 108 62" aria-hidden="true">
    {([["#ff778e", 0, 25], ["#ffa371", 25, 20], ["#edcb7c", 45, 10], ["#94d5ab", 55, 20], ["#51dbae", 75, 25]] as const).map(([color, start, width]) =>
      <path key={color} d="M 8 54 A 46 46 0 0 1 100 54" pathLength="100" stroke={color} strokeWidth="8"
        fill="none" strokeDasharray={(width - 1.6) + " 100"} strokeDashoffset={-start - .8}/>)}
    <g transform={"rotate(" + angle + " 54 54)"}>
      <path d="M14 54 54 50 54 58Z" fill="currentColor"/>
      <circle cx="54" cy="54" r="6" fill="currentColor"/>
      <circle cx="54" cy="54" r="2.5" fill="var(--surface)"/>
    </g>
  </svg>;
}

export default function MarketHighlights({ loading, sentiment, spy, qqq, marketDate, today, focus, onFocusChange }: Props) {
  const score = sentiment?.value;
  const day = sentiment?.as_of;
  const lagging = day && (day < marketDate || Date.parse(today) - Date.parse(day) > 4 * 86_400_000);
  const rating = sentimentLabel(sentiment?.rating);
  return <section className="market-highlights" aria-label="Sentiment and drawdowns" aria-busy={loading}>
    <button type="button" className="market-highlight market-sentiment"
      aria-pressed={focus === "fear_greed"} disabled={score == null}
      onClick={() => onFocusChange("fear_greed")}>
      <span className="highlight-label">CNN Fear &amp; Greed</span>
      <span className="highlight-value">
        <strong>{loading ? <span className="skeleton"/> : score == null ? "—" : score.toFixed(1)}</strong>
        {score != null && <span className="sentiment-rating" data-rating={sentiment?.rating}>{rating}</span>}
      </span>
      {score != null && sentiment && <>
        <span className="highlight-meta">{lagging ? "As of " + formatDate(day, today) : changeLabel(sentiment)}</span>
        <SentimentGauge score={score}/>
      </>}
    </button>
    {([["SPY", spy], ["QQQ", qqq]] as const).map(([ticker, series]) => {
      const current = series?.history.at(-1);
      return <button key={ticker} type="button" className="market-highlight market-drawdown"
        aria-pressed={focus === series?.id} disabled={!current}
        onClick={() => series && onFocusChange(series.id)}>
        <span className="highlight-label">{ticker} drawdown</span>
        <strong className="highlight-value">{loading ? <span className="skeleton"/> : current ? drawdownLabel(current.value) : "—"}</strong>
        {current && series && <>
          <span className="highlight-meta">ATH <b>{money(current.peak)}</b></span>
          <Sparkline points={series.history} drawdown/>
        </>}
      </button>;
    })}
  </section>;
}
