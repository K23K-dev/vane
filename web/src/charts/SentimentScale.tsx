export default function SentimentScale({ score }: { score: number }) {
  return <span className="sentiment-scale" aria-hidden="true">
    <i/><i/><i/><i/><i/>
    <b style={{ left: score + "%" }}/>
  </span>;
}
