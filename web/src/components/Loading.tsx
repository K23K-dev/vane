import "./Loading.css";

export function LoadingRows({ label, rows }: { label: string; rows: number }) {
  return <div className="loading-rows" role="status">
    <span className="sr-only">{label}</span>
    {Array.from({length: rows}, (_, i) =>
      <div key={i} aria-hidden="true"><span/><span/><span/></div>
    )}
  </div>;
}

export function LoadingChart({ label }: { label: string }) {
  return <div className="loading-chart" role="status">
    <div className="loading-chart-header" aria-hidden="true"><span/><span/><span/></div>
    <div className="loading-plot"><span>{label}</span></div>
    <div className="loading-axis" aria-hidden="true"><span/><span/><span/><span/><span/></div>
  </div>;
}
