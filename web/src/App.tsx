import { useEffect, useState, type MouseEvent } from "react";
import { Activity, CalendarDays, ChartCandlestick, Landmark, LayoutDashboard, ChartNoAxesCombined, Layers3, PanelLeftClose, PanelLeftOpen, TrendingUp, Waves } from "lucide-react";
import MarketOverview from "./features/market/MarketOverview";
import ViewBoundary, { lazyView } from "./components/ViewBoundary";
import { useMarket } from "./features/market/useMarket";
import type { OptionSide } from "./features/options/options";
import { normalizeTicker } from "./lib/ticker";
import { readLocal, saveLocal } from "./lib/storage";
import { TabCacheProvider } from "./lib/tabCache";

const loaders = {
  market: undefined,
  macro: () => import("./features/macro/Macro"),
  cycles: () => import("./features/cycles/MarketCycles"),
  signals: () => import("./features/signals/MarketSignals"),
  technicals: () => import("./features/technicals/Technicals"),
  options: () => import("./features/options/OptionsMonitor"),
  calendar: () => import("./features/calendar/Calendar"),
  backtest: () => import("./features/backtest/Backtest"),
  projection: () => import("./features/projection/Projection"),
};
const Macro = lazyView(loaders.macro);
const MarketCycles = lazyView(loaders.cycles);
const MarketSignals = lazyView(loaders.signals);
const Technicals = lazyView(loaders.technicals);
const OptionsMonitor = lazyView(loaders.options);
const Calendar = lazyView(loaders.calendar);
const Backtest = lazyView(loaders.backtest);
const Projection = lazyView(loaders.projection);
const backtestEnabled = import.meta.env.VITE_HOSTED_RESEARCH === "1"
  || ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
const views = ([
  { id: "market", label: "Market", icon: LayoutDashboard },
  { id: "macro", label: "Macro", icon: Landmark },
  { id: "cycles", label: "Cycles", icon: Waves },
  { id: "signals", label: "Signals", icon: Activity },
  { id: "technicals", label: "Technicals", icon: ChartCandlestick },
  { id: "backtest", label: "Backtest", icon: ChartNoAxesCombined },
  { id: "projection", label: "Projection", icon: TrendingUp },
  { id: "options", label: "Options", icon: Layers3 },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
] as const).filter(item => backtestEnabled || item.id !== "backtest");
type AppView = typeof views[number]["id"];

// Warm only the module. Data requests and error handling belong to the opened tab.
function warmView(id: AppView) {
  void loaders[id]?.().catch(() => {});
}

function viewUrl(view: AppView, side?: OptionSide, symbol?: string) {
  if (view === "market") return "/";
  const params = new URLSearchParams({view});
  if (view === "options" && side === "call") params.set("strategy", "covered-call");
  if ((view === "options" || view === "technicals") && symbol) params.set("symbol", symbol);
  return "/?" + params;
}

const bitcoinUrl = "/?asset=btc";
const compactKey = "disclosed.compact-nav";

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
  if (view === "cycles") {
    const previous = params.toString();
    for (const key of ["asset", "history", "scope", "year"]) params.delete(key);
    if (params.get("period") === "1M") params.delete("period");
    if (params.toString() !== previous) return { view, replace: "/?" + params };
  }
  if (view === "technicals" || view === "options") {
    const symbol = normalizeTicker(params.get("symbol") ?? "") || undefined;
    if (view === "technicals") return { view, symbol };
    return { view, side: params.get("strategy") === "covered-call" ? "call" : "put", symbol };
  }
  const hash = window.location.hash.slice(1);
  if (!view && (hash === "calendar" || (backtestEnabled && hash === "backtest"))) {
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
  const [compact, setCompact] = useState(() => readLocal(compactKey) === "true");
  const market = useMarket((view === "market" && !cryptoOpen) || view === "cycles" || view === "signals" || view === "options");
  function volatility(id: "vix" | "vxn") {
    if (market.saved || !market.data) return null;
    const reading = market.data.indicators.find(indicator => indicator.id === id);
    if (!reading?.as_of || (market.data.expected_session && reading.as_of < market.data.expected_session)) return null;
    return reading.value;
  }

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

  function selectTicker(ticker: string) {
    window.history.replaceState(window.history.state, "", viewUrl(view, side, ticker));
    setPage({ view, side, symbol: ticker });
  }

  return (
    <div className={"app-shell" + (compact ? " compact-nav" : "")}>
      <header className="site-header">
        <div className="site-bar">
          <a
            className="wordmark"
            href="/"
            aria-label="Vane — open Market overview"
            onClick={(event) => handleClientNavigation(event, () => openView("market"))}
          >
            <img src="/favicon.svg?vane-3" alt="" width="28" height="28"/>
            <strong>Vane</strong>
          </a>

          <nav className="global-nav" aria-label="Primary navigation">
            {views.map(({ id, label, icon: Icon }) => (
              <a key={id} href={viewUrl(id)} aria-current={view === id ? "page" : undefined}
                onPointerEnter={() => warmView(id)} onFocus={() => warmView(id)}
                onClick={event => handleClientNavigation(event, () => openView(id))} aria-label={label} title={label}>
                <Icon aria-hidden="true"/><span>{label}</span>
              </a>
            ))}
          </nav>
          <button className="nav-collapse" type="button" aria-label={compact ? "Expand navigation" : "Collapse navigation"}
            title={compact ? "Expand navigation" : "Collapse navigation"} onClick={() => {
              setCompact(!compact);
              saveLocal(compactKey, String(!compact));
            }}>
            {compact ? <PanelLeftOpen aria-hidden="true"/> : <PanelLeftClose aria-hidden="true"/>}
            <span>{compact ? "Expand" : "Collapse"}</span>
          </button>
        </div>
      </header>

      <ViewBoundary key={view} label={views.find(item => item.id === view)!.label}>
        {view === "market" && <MarketOverview {...market} onSignals={() => openView("signals")}
          cryptoOpen={cryptoOpen} onCryptoChange={open => {
            if (open === cryptoOpen) return;
            window.history.replaceState(window.history.state, "", open ? bitcoinUrl : "/");
            setPage({ view: "market", cryptoOpen: open });
          }}/>}
        {view === "macro" && <Macro/>}
        {view === "cycles" && <MarketCycles {...market}/>}
        {view === "signals" && <MarketSignals {...market}/>}
        {view === "technicals" && <Technicals symbol={symbol} onSymbolChange={selectTicker}/>}
        {view === "backtest" && <Backtest/>}
        {view === "projection" && <Projection/>}
        {view === "options" && (
          <OptionsMonitor side={side} symbol={symbol} onStrategy={next => openView("options", next, symbol)}
            onSymbolChange={selectTicker}
            vxn={volatility("vxn")} vix={volatility("vix")} />
        )}
        {view === "calendar" && <Calendar/>}
      </ViewBoundary>
    </div>
  );
}
