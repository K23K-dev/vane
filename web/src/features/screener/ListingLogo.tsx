import { useState } from "react";
import { displayTicker } from "../../lib/ticker";

// A fund usually shares its manager's mark. Match a named brand, never a
// constituent of the fund or a company with a similar ticker.
const issuers: [RegExp, string][] = [
  [/^Vanguard\b/i, "vanguard.com"],
  [/^(?:iShares|BlackRock)\b/i, "ishares.com"],
  [/^(?:State Street|SPDR|SSGA)\b/i, "ssga.com"],
  [/^Invesco\b/i, "invesco.com"],
  [/^Schwab\b/i, "schwab.com"],
  [/^J\.?P\.?\s?Morgan\b/i, "jpmorgan.com"],
  [/^ARK\b/i, "ark-funds.com"],
  [/^Fidelity\b/i, "fidelity.com"],
  [/^ProShares\b/i, "proshares.com"],
  [/^VanEck\b/i, "vaneck.com"],
  [/^Global X\b/i, "globalxetfs.com"],
  [/^Dimensional\b/i, "dimensional.com"],
  [/^Goldman Sachs\b/i, "goldmansachs.com"],
  [/^Franklin\b/i, "franklintempleton.com"],
  [/^First Trust\b/i, "ftportfolios.com"],
  [/^Direxion\b/i, "direxion.com"],
  [/^WisdomTree\b/i, "wisdomtree.com"],
  [/^PIMCO\b/i, "pimco.com"],
  [/^Capital Group\b/i, "capitalgroup.com"],
  [/^American Century\b/i, "americancentury.com"],
  [/^T\. Rowe Price\b/i, "troweprice.com"],
  [/^Grayscale\b/i, "grayscale.com"],
];

type Props = {symbol: string; name: string; logo?: string; etf: boolean};

export function ListingLogo({symbol, name, logo, etf}: Props) {
  const brand = etf ? issuers.find(([pattern]) => pattern.test(name))?.[1] : undefined;
  const png = logo && /^https:\/\/s\.yimg\.com\/lb\/brands\/[\w-]+\.png$/.test(logo) ? logo : "";
  const ticker = encodeURIComponent(displayTicker(symbol).replace(/-P[A-Z]$/, ""));
  const listed = "https://financialmodelingprep.com/image-stock/" + encodeURIComponent(symbol) + ".png";
  const sources = [png, ...(brand
    ? ["https://logoapi.sh/icon/" + brand + ".svg?fallback=404", "https://icons.duckduckgo.com/ip3/" + brand + ".ico", listed]
    : ["https://logoapi.sh/icon/ticker/" + ticker + ".svg?fallback=404", listed])].filter(Boolean);
  const label = symbol.slice(0, 2);
  const tile = brand === "vanguard.com" || (!etf && symbol === "TSLA");
  const enlarge = /^(AAPL|AMZN|GOOG|SPCX|QQQ)$/.test(symbol) || brand === "invesco.com";
  return <Mark key={sources.join("|")} label={label} sources={sources} size={tile ? "tile" : enlarge ? "large" : "normal"}/>;
}

function Mark({label, sources, size}: {label: string; sources: string[]; size: string}) {
  const [i, setIndex] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const src = sources[i];
  const next = () => {setLoaded(false); setIndex(n => n + 1);};
  return <span className="listing-logo" aria-hidden="true" data-loaded={loaded}
    data-size={size} data-tone={label.charCodeAt(0) % 5}>
    {!loaded && <span>{label}</span>}
    {src && <img key={src} alt="" src={src} loading="lazy" decoding="async"
      referrerPolicy="no-referrer" onError={next} onLoad={event => {
        const {naturalWidth: w, naturalHeight: h} = event.currentTarget;
        if (!w || !h || w > 1.8 * h || h > 1.8 * w) next();
        else setLoaded(true);
      }}/>}
  </span>;
}
