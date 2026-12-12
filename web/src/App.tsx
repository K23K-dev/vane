import { useEffect, useRef, useState, type MouseEvent } from "react";
import { CalendarDays, ChartCandlestick, Layers3, PanelTopClose, PanelTopOpen } from "lucide-react";
import EarningsCalendar, { type SavedEarnings } from "./components/EarningsCalendar";
import MarketOverview from "./components/MarketOverview";
import OptionsMonitor from "./components/OptionsMonitor";
import { fetchJson } from "./lib/api";
import type { MarketSnapshot } from "./lib/market";
import { rememberMarket, savedMarket } from "./lib/marketPreview";
import type { OptionSide } from "./lib/options";
import { pollVisible } from "./lib/refresh";
import { recentlyLoaded, TabCacheProvider } from "./lib/tabCache";

const views = [
  { id: "market", label: "Market", icon: ChartCandlestick },
  { id: "options", label: "Options", icon: Layers3 },
  { id: "earnings", label: "Earnings", icon: CalendarDays },
] as const;
type AppView = typeof views[number]["id"];

function viewUrl(view: AppView, side?: OptionSide) {
  if (view === "options" && side === "call") return "/?view=options&strategy=covered-call";
  return view === "market" ? "/" : "/?view=" + view;
}

function readLocation(): { view: AppView; side?: OptionSide; replace?: string } {
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("view");
  if (requested === "puts" && !params.has("ticker")) return { view: "options", replace: viewUrl("options") };
  const view = views.find(item => item.id === requested)?.id;
  if (params.has("ticker") || (requested && !view)) return { view: "market", replace: "/" };
  if (view === "options") return { view, side: params.get("strategy") === "covered-call" ? "call" : "put" };
  if (window.location.hash === "#earnings") {
    return { view: "earnings", replace: viewUrl("earnings") };
  }
  return { view: view ?? "market" };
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
  const [{ view, side = "put" }, setPage] = useState(readLocation);
  const [compact, setCompact] = useState(() => {
    try { return localStorage.getItem("disclosed.compact-nav") === "true"; } catch { return false; }
  });
  const [market, setMarket] = useState<MarketSnapshot | null>(savedMarket);
  const [showingSaved, setShowingSaved] = useState(!!market);
  const lastMarket = useRef<{ received: number; revision: number } | null>(null);
  const [marketError, setMarketError] = useState("");
  const [marketBusy, setMarketBusy] = useState(false);
  const [marketRevision, setMarketRevision] = useState(0);
  const [lastEarnings, setLastEarnings] = useState<SavedEarnings | null>(null);
  const marketActive = view === "market" || view === "options";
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
      const { view, side, replace } = readLocation();
      if (replace) window.history.replaceState(window.history.state, "", replace);
      setPage({ view, side });
    }
    syncFromLocation();
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  function openView(nextView: AppView, nextSide?: OptionSide) {
    if (view === nextView && (!nextSide || side === nextSide)) return;
    window.history.pushState({}, "", viewUrl(nextView, nextSide));
    setPage({ view: nextView, side: nextSide });
    document.documentElement.scrollTop = 0;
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

      {view === "market" && (
        <MarketOverview data={market} loading={marketBusy} saved={showingSaved} error={marketError} revision={marketRevision}
          onRefresh={() => setMarketRevision(value => value + 1)} />
      )}
      {view === "options" && (
        <OptionsMonitor side={side} onStrategy={next => openView("options", next)}
          vxn={vxn?.as_of ? vxn.value : null} vix={vix?.as_of ? vix.value : null} />
      )}

      {view === "earnings" && <EarningsCalendar saved={lastEarnings} onUpdate={setLastEarnings} />}
    </div>
  );
}
