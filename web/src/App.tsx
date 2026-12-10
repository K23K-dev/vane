import { useEffect, useState, type MouseEvent } from "react";
import { CalendarDays, ChartCandlestick, Layers3, Newspaper, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Discover, { type DiscoverStatus } from "./components/Discover";
import EarningsCalendar, { type SavedEarnings } from "./components/EarningsCalendar";
import MarketOverview from "./components/MarketOverview";
import PutMonitor from "./components/PutMonitor";
import { getMarket, type MarketSnapshot } from "./lib/market";
import { getDiscoverData, type DiscoverData, type SideFilter } from "./lib/api";
import { pollVisible } from "./lib/refresh";

const views = [
  { id: "market", label: "Market", icon: ChartCandlestick },
  { id: "puts", label: "Put monitor", icon: Layers3 },
  { id: "earnings", label: "Earnings", icon: CalendarDays },
  { id: "discover", label: "Discover", icon: Newspaper },
] as const;
type AppView = typeof views[number]["id"];

function viewUrl(view: AppView) {
  return view === "market" ? "/" : "/?view=" + view;
}

function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <i /><i /><i /><i />
    </span>
  );
}

function readView(): AppView {
  const params = new URLSearchParams(window.location.search);
  if (params.has("ticker")) return "market";
  const view = params.get("view");
  if ((!view || view === "market") && window.location.hash === "#earnings") return "earnings";
  return views.find(item => item.id === view)?.id ?? "market";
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
  const [view, setView] = useState<AppView>(readView);
  const [compact, setCompact] = useState(() => {
    try { return localStorage.getItem("disclosed.compact-nav") === "true"; } catch { return false; }
  });
  const [discoverSide, setDiscoverSide] = useState<SideFilter>("both");
  const [discoverStatus, setDiscoverStatus] = useState<DiscoverStatus>("loading");
  const [discoverData, setDiscoverData] = useState<DiscoverData | null>(null);
  const [discoverError, setDiscoverError] = useState("");
  const [discoverRetryVersion, setDiscoverRetryVersion] = useState(0);
  const [market, setMarket] = useState<MarketSnapshot | null>(null);
  const [marketError, setMarketError] = useState("");
  const [marketBusy, setMarketBusy] = useState(false);
  const [marketRevision, setMarketRevision] = useState(0);
  const [lastEarnings, setLastEarnings] = useState<SavedEarnings | null>(null);
  const marketActive = view === "market" || view === "puts";
  useEffect(() => {
    if (!marketActive) return;
    return pollVisible(async (signal) => {
      setMarketBusy(true);
      setMarketError("");
      try {
        const next = await getMarket(signal);
        if (!signal.aborted) setMarket(next);
      } catch (reason) {
        if (!signal.aborted) setMarketError(reason instanceof Error ? reason.message : "Market data unavailable.");
      } finally {
        if (!signal.aborted) setMarketBusy(false);
      }
    });
  }, [marketActive, marketRevision]);
  const vxn = market?.indicators.find(indicator => indicator.id === "vxn");

  useEffect(() => {
    function syncFromLocation() {
      const params = new URLSearchParams(window.location.search);
      if (params.has("ticker") || params.get("view") === "research") {
        window.history.replaceState(window.history.state, "", "/");
      } else if (readView() === "earnings" && window.location.hash === "#earnings") {
        window.history.replaceState(window.history.state, "", viewUrl("earnings"));
      }
      setView(readView());
    }
    syncFromLocation();
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  useEffect(() => {
    if (view !== "discover") return;
    let hasResult = false;
    setDiscoverStatus("loading");
    setDiscoverData(null);
    setDiscoverError("");
    return pollVisible(async (signal) => {
      try {
        const nextData = await getDiscoverData(discoverSide, signal);
        if (signal.aborted) return;
        hasResult = true;
        setDiscoverData(nextData);
        setDiscoverStatus("ready");
      } catch (reason) {
        if (signal.aborted || hasResult) return;
        setDiscoverStatus("error");
        setDiscoverError(reason instanceof Error ? reason.message : "Market activity is unavailable");
      }
    });
  }, [view, discoverSide, discoverRetryVersion]);

  function openView(nextView: AppView) {
    if (view === nextView) return;
    window.history.pushState({}, "", viewUrl(nextView));
    setView(nextView);
    document.documentElement.scrollTop = 0;
  }

  return (
    <div className={"app-shell" + (compact ? " compact-nav" : "")}>
      <header className="site-header">
        <a
          className="wordmark"
          href="/"
          aria-label="Disclosed — open Market overview"
          onClick={(event) => handleClientNavigation(event, () => openView("market"))}
        >
          <BrandMark />
          <strong>Disclosed</strong>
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
            try { localStorage.setItem("disclosed.compact-nav", String(!compact)); } catch { /* This session can still collapse the sidebar. */ }
          }}>
          {compact ? <PanelLeftOpen aria-hidden="true"/> : <PanelLeftClose aria-hidden="true"/>}
          <span>Collapse sidebar</span>
        </button>
      </header>

      {view === "market" && (
        <MarketOverview data={market} loading={marketBusy} error={marketError}
          onRefresh={() => setMarketRevision(value => value + 1)} />
      )}
      {view === "puts" && (
        <PutMonitor vxn={vxn?.value != null && vxn.as_of ? { value: vxn.value, asOf: vxn.as_of } : null} />
      )}

      {view === "earnings" && <EarningsCalendar saved={lastEarnings} onUpdate={setLastEarnings} />}
      {view === "discover" && (
        <Discover
          data={discoverData}
          status={discoverStatus}
          error={discoverError}
          side={discoverSide}
          onSideChange={setDiscoverSide}
          onRetry={() => setDiscoverRetryVersion((version) => version + 1)}
        />
      )}
    </div>
  );
}
