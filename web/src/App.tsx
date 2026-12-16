import { lazy, Suspense, useEffect, useRef, useState, type MouseEvent } from "react";
import { Activity, CalendarDays, ChartCandlestick, ChartNoAxesCombined, Layers3, ListFilter, PanelTopClose, PanelTopOpen } from "lucide-react";
import MarketOverview from "./features/market/MarketOverview";
import OptionsMonitor from "./features/options/OptionsMonitor";
import { fetchJson } from "./lib/api";
import type { MarketSnapshot } from "./lib/market";
import { rememberMarket, savedMarket } from "./lib/marketPreview";
import type { OptionSide } from "./features/options/options";
import { normalizeTicker } from "./lib/ticker";
import { pollVisible } from "./lib/refresh";
import { recentlyLoaded, TabCacheProvider } from "./lib/tabCache";

const MarketSignals = lazy(() => import("./features/signals/MarketSignals"));
const Calendar = lazy(() => import("./features/calendar/Calendar"));
const hosted = import.meta.env.VITE_HOSTED_RESEARCH === "1";
const StockScreener = lazy(() => import("./features/screener/StockScreener"));
const PublicScreener = lazy(() => import("./features/screener/PublicScreener"));
const Backtest = lazy(() => import("./features/backtest/Backtest"));
const research = hosted || ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
const views = ([
  { id: "market", label: "Market", icon: ChartCandlestick },
  { id: "signals", label: "Signals", icon: Activity },
  { id: "screener", label: "Screener", icon: ListFilter },
  { id: "backtest", label: "Backtest", icon: ChartNoAxesCombined },
  { id: "options", label: "Options", icon: Layers3 },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
] as const).filter(item => research || (item.id !== "screener" && item.id !== "backtest"));
type AppView = typeof views[number]["id"];

function viewUrl(view: AppView, side?: OptionSide, symbol?: string) {
  if (view === "market") return "/";
  const params = new URLSearchParams({view});
  if (view === "options" && side === "call") params.set("strategy", "covered-call");
  if (view === "options" && symbol) params.set("symbol", symbol);
  return "/?" + params;
}

const bitcoinUrl = "/?asset=btc";

function readLocation(): { view: AppView; side?: OptionSide; symbol?: string; cryptoOpen?: boolean; replace?: string } {
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("view");
  if (params.has("ticker")) return { view: "market", replace: "/" };
  if (requested === "puts") return { view: "options", replace: viewUrl("options") };
  if (requested === "crypto" || (!requested && window.location.hash === "#crypto")) {
    return { view: "market", cryptoOpen: true, replace: bitcoinUrl };
  }
  if (requested === "earnings" || (!requested && window.location.hash === "#earnings")) {
    return { view: "calendar", replace: viewUrl("calendar") };
  }
  const view = views.find(item => item.id === requested)?.id;
  if (requested && !view) return { view: "market", replace: "/" };
  if (view === "market" && params.get("study") === "conditions") {
    return { view: "signals", replace: viewUrl("signals") };
  }
  if (view === "options") {
    const symbol = normalizeTicker(params.get("symbol") ?? "") || undefined;
    return { view, side: params.get("strategy") === "covered-call" ? "call" : "put", symbol };
  }
  const hash = window.location.hash.slice(1);
  if (!view && (hash === "calendar" || (research && hash === "backtest"))) {
    return { view: hash, replace: viewUrl(hash) };
  }
  return { view: view ?? "market", cryptoOpen: (!view || view === "market") && params.get("asset") === "btc" };
}

function handleClientNavigation(event: MouseEvent<HTMLAnchorElement>, action: () => void) {
  if (
    event.button !== 0
    || event.metaKey
    || event.ctrlKey
    || event.shiftKey
    || event.altKey
  ) return;
  event.preventDefault();
  action();
}

export default function App() {
  return <TabCacheProvider><Dashboard/></TabCacheProvider>;
}

function Dashboard() {
  const [{ view, side = "put", symbol, cryptoOpen = false }, setPage] = useState(readLocation);
  const [compact, setCompact] = useState(() => {
    try { return localStorage.getItem("disclosed.compact-nav") === "true"; } catch { return false; }
  });
  const [market, setMarket] = useState<MarketSnapshot | null>(savedMarket);
  const [showingSaved, setShowingSaved] = useState(!!market);
  const lastMarket = useRef<{ received: number; revision: number } | null>(null);
  const [marketError, setMarketError] = useState("");
  const [marketBusy, setMarketBusy] = useState(false);
  const [marketRevision, setMarketRevision] = useState(0);
  const marketActive = view === "market" || view === "signals" || view === "options";
  useEffect(() => {
    if (!marketActive) return;
    return pollVisible(async (signal) => {
      const last = lastMarket.current;
      if (last?.revision === marketRevision && recentlyLoaded(last.received)) return;
      setMarketBusy(true);
      setMarketError("");
      try {
        const next = await fetchJson<MarketSnapshot>("/api/market/summary", signal);
        if (signal.aborted) return;
        lastMarket.current = { received: Date.now(), revision: marketRevision };
        // Replace the browser preview on first load, even if only source notes changed.
        setMarket(previous => last && previous?.as_of === next.as_of ? previous : next);
        setShowingSaved(false);
        rememberMarket(next);
      } catch (reason) {
        if (!signal.aborted) setMarketError(reason instanceof Error ? reason.message : "Market data unavailable.");
      } finally {
        if (!signal.aborted) setMarketBusy(false);
      }
    });
  }, [marketActive, marketRevision]);
  const vxn = !showingSaved ? market?.indicators.find(indicator => indicator.id === "vxn") : null;
  const vix = !showingSaved ? market?.indicators.find(indicator => indicator.id === "vix") : null;

  useEffect(() => {
    function syncFromLocation() {
      const { replace, ...page } = readLocation();
      if (replace) window.history.replaceState(window.history.state, "", replace);
      setPage(page);
    }
    syncFromLocation();
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  function openView(nextView: AppView, nextSide?: OptionSide, symbol?: string) {
    if (view === nextView && !cryptoOpen && (!nextSide || side === nextSide)) return;
    window.history.pushState({}, "", viewUrl(nextView, nextSide, symbol));
    setPage({ view: nextView, side: nextSide, symbol });
    document.documentElement.scrollTop = 0;
  }

  const marketProps = {
    data: market, loading: marketBusy, saved: showingSaved, error: marketError, revision: marketRevision,
    onRefresh: () => setMarketRevision(value => value + 1),
  };

  return (
    <div className={"app-shell" + (compact ? " compact-nav" : "")}>
      <header className="site-header">
        <div className={research ? "site-bar local-nav" : "site-bar"}>
          <a
            className="wordmark"
            href="/"
            aria-label="Vane — open Market overview"
            onClick={(event) => handleClientNavigation(event, () => openView("market"))}
          >
            <img src="/favicon.svg?vane" alt="" width="28" height="28"/>
            <strong>Vane</strong>
          </a>

          <nav className="global-nav" aria-label="Primary navigation">
            {views.map(({ id, label, icon: Icon }) => (
              <a key={id} href={viewUrl(id)} aria-current={view === id ? "page" : undefined}
                onClick={event => handleClientNavigation(event, () => openView(id))} aria-label={label} title={label}>
                <Icon aria-hidden="true"/><span>{label}</span>
              </a>
            ))}
          </nav>
          <button className="nav-collapse" type="button" aria-label={compact ? "Expand navigation" : "Collapse navigation"}
            title={compact ? "Expand navigation" : "Collapse navigation"} onClick={() => {
              setCompact(!compact);
              try { localStorage.setItem("disclosed.compact-nav", String(!compact)); } catch { /* Storage is optional. */ }
            }}>
            {compact ? <PanelTopOpen aria-hidden="true"/> : <PanelTopClose aria-hidden="true"/>}
          </button>
        </div>
      </header>

      {view === "market" && <MarketOverview {...marketProps} onSignals={() => openView("signals")}
        cryptoOpen={cryptoOpen} onCryptoChange={open => {
          window.history.replaceState(window.history.state, "", open ? bitcoinUrl : "/");
          setPage({ view: "market", cryptoOpen: open });
        }}/>}
      {view === "signals" && (
        <Suspense fallback={<main role="status">Loading market signals…</main>}>
          <MarketSignals {...marketProps}/>
        </Suspense>
      )}
      {view === "screener" && (
        <Suspense fallback={<main role="status">Loading screener…</main>}>
          {hosted ? <PublicScreener/> : <StockScreener onOptions={ticker => openView("options", "put", ticker)}/>}
        </Suspense>
      )}
      {view === "backtest" && (
        <Suspense fallback={<main role="status">Loading backtest…</main>}>
          <Backtest/>
        </Suspense>
      )}
      {view === "options" && (
        <OptionsMonitor side={side} symbol={symbol} onStrategy={next => openView("options", next, symbol)}
          onSymbolChange={ticker => {
            window.history.replaceState(window.history.state, "", viewUrl("options", side, ticker));
            setPage({ view, side, symbol: ticker });
          }}
          vxn={vxn?.as_of ? vxn.value : null} vix={vix?.as_of ? vix.value : null} />
      )}

      {view === "calendar" && (
        <Suspense fallback={<main role="status">Loading calendar…</main>}>
          <Calendar/>
        </Suspense>
      )}
    </div>
  );
}
