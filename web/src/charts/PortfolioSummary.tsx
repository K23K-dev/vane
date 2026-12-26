import "./PortfolioSummary.css";

export type PortfolioMetric = {
  label: string;
  value: string;
  marker?: string;
  title?: string;
  tone?: "profit" | "loss";
};

export default function PortfolioSummary({metrics}: {metrics: PortfolioMetric[]}) {
  return <dl className="pc-legend" data-count={metrics.length}>
    {metrics.map(({label, value, marker, title, tone}, i) => <div key={i}>
      <dt>{marker && <i aria-hidden="true" style={{background: marker}}/>}<span>{label}</span></dt>
      <dd className={tone} title={title}>{value}</dd>
    </div>)}
  </dl>;
}
