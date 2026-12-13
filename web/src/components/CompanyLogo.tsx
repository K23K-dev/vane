import { useState } from "react";
import { displayTicker } from "../lib/ticker";
import "./CompanyLogo.css";

export function CompanyLogo({ symbol }: { symbol: string }) {
  const [failed, setFailed] = useState(false);
  const ticker = encodeURIComponent(displayTicker(symbol));
  return <span className="company-logo" aria-hidden="true" data-fallback={failed}>
    {failed ? symbol.slice(0, 2) : <img src={`https://logoapi.sh/icon/ticker/${ticker}.svg`} alt=""
      loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)}/>}
  </span>;
}
