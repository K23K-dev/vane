import { lazy, Suspense, useEffect, useState, type MouseEvent } from "react";
import Discover, { type DiscoverStatus } from "./components/Discover";
import SearchBox from "./components/SearchBox";
import {
  getChartData,
  getDiscoverData,
  type ChartData,
  type DiscoverData,
  type SideFilter,
} from "./lib/api";

const ResearchDesk = lazy(() => import("./components/ResearchDesk"));

type LoadStatus = "idle" | "loading" | "ready" | "error";
type AppView = "discover" | "research";

function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <i /><i /><i /><i />
    </span>
  );
}

function LoadingState({ ticker }: { ticker: string }) {
  return (
    <main className="loading-workspace" role="status" aria-live="polite">
      <div className="loading-workspace__heading">
        <span>{ticker}</span>
        <div>
          <h1>Loading insider activity</h1>
          <p>Matching price history with recent public Form 4 purchases and sales.</p>
        </div>
      </div>

      <div className="loading-desk" aria-hidden="true">
        <div className="loading-index">
          <i className="loading-block loading-block--title" />
          <div className="loading-segments"><i /><i /><i /></div>
          <div className="loading-density">{Array.from({ length: 30 }, (_, index) => <i key={index} style={{ height: `${34 + ((index * 29) % 58)}%` }} />)}</div>
          <div className="loading-rows">{Array.from({ length: 7 }, (_, index) => <i key={index} />)}</div>
        </div>
        <div className="loading-chart">
          <div className="loading-chart__grid">{Array.from({ length: 4 }, (_, index) => <i key={index} />)}</div>
          <svg className="loading-chart__path" viewBox="0 0 900 270" preserveAspectRatio="none">
            <path pathLength="1" d="M0 220 C45 205 68 228 110 193 S175 172 210 187 S270 155 315 167 S365 126 410 144 S468 112 510 128 S570 91 615 110 S680 64 730 91 S800 54 845 69 S880 40 900 47" />
          </svg>
          <span className="loading-chart__scan" />
          <span className="loading-chart__marker loading-chart__marker--purchase">P</span>
          <span className="loading-chart__marker loading-chart__marker--sale">S</span>
          <div className="loading-chart__volume">{Array.from({ length: 36 }, (_, index) => <i key={index} style={{ height: `${16 + ((index * 23) % 72)}%` }} />)}</div>
        </div>
        <div className="loading-dossier">
          <i className="loading-block loading-block--title" />
          <i className="loading-block loading-block--name" />
          <i className="loading-block loading-block--short" />
          <div className="loading-facts">{Array.from({ length: 6 }, (_, index) => <i key={index} />)}</div>
          <div className="loading-timeline"><i /><i /><i /></div>
          <i className="loading-block loading-block--action" />
        </div>
      </div>
    </main>
  );
}

function DisclosureRail() {
  return (
    <aside className="hero-rail" aria-labelledby="hero-rail-title">
      <div className="hero-rail__head">
        <div>
          <span>Disclosure path</span>
          <h2 id="hero-rail-title">How a trade reaches the chart</h2>
        </div>
        <div className="hero-rail__legend" aria-label="Marker legend">
          <span><i className="hero-rail__legend-mark hero-rail__legend-mark--purchase">P</i>Purchase</span>
          <span><i className="hero-rail__legend-mark hero-rail__legend-mark--sale">S</i>Sale</span>
        </div>
      </div>

      <div className="hero-rail__plot" aria-hidden="true">
        <svg viewBox="0 0 720 330" preserveAspectRatio="none">
          <g className="hero-rail__grid">
            <path d="M0 66H720M0 132H720M0 198H720M0 264H720" />
            <path d="M120 0V330M240 0V330M360 0V330M480 0V330M600 0V330" />
          </g>
          <path className="hero-rail__trace" pathLength="1" d="M0 268 52 248 94 257 142 213 186 226 236 181 281 198 331 153 378 171 426 122 475 145 526 91 574 110 622 64 674 82 720 42" />
        </svg>
        <span className="hero-rail__marker hero-rail__marker--sale">S</span>
        <span className="hero-rail__public-line"><span>Public on chart</span></span>
        <span className="hero-rail__marker hero-rail__marker--purchase">P</span>
      </div>

      <ol className="hero-rail__stages">
        <li><strong>Trade</strong><span>Insider executes</span></li>
        <li><strong>Filed</strong><span>Form 4 reaches the SEC</span></li>
        <li className="is-public"><strong>Public on chart</strong><span>Marker lands on a market session</span></li>
      </ol>
    </aside>
  );
}

function EmptyState({ onSelect }: { onSelect: (ticker: string) => void }) {
  return (
    <main className="start-state">
      <section className="start-state__copy">
        <p className="start-state__eyebrow">Form 4 / Price context</p>
        <h1>See when insider trades <span>became public.</span></h1>
        <p className="start-state__lede">Search a U.S. stock to place five years of Form 4 purchases and sales on its price chart.</p>
        <div className="start-state__examples">
          <span>Open research</span>
          {(["AAPL", "NVDA", "JPM"] as const).map((ticker) => (
            <button type="button" onClick={() => onSelect(ticker)} key={ticker}>{ticker}</button>
          ))}
        </div>
      </section>
      <DisclosureRail />
    </main>
  );
}

function locationState(): { view: AppView; ticker: string } {
  const params = new URLSearchParams(window.location.search);
  const ticker = params.get("ticker")?.trim().toUpperCase() ?? "";
  return {
    ticker,
    view: ticker || params.get("view") === "research" ? "research" : "discover",
  };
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
  const [view, setView] = useState<AppView>(() => locationState().view);
  const [ticker, setTicker] = useState(() => locationState().ticker);
  const [filter, setFilter] = useState<SideFilter>("both");
  const [status, setStatus] = useState<LoadStatus>(() => locationState().ticker ? "loading" : "idle");
  const [data, setData] = useState<ChartData | null>(null);
  const [error, setError] = useState("");
  const [retryVersion, setRetryVersion] = useState(0);
  const [discoverSide, setDiscoverSide] = useState<SideFilter>("both");
  const [discoverStatus, setDiscoverStatus] = useState<DiscoverStatus>("loading");
  const [discoverData, setDiscoverData] = useState<DiscoverData | null>(null);
  const [discoverError, setDiscoverError] = useState("");
  const [discoverRetryVersion, setDiscoverRetryVersion] = useState(0);

  useEffect(() => {
    function syncFromLocation() {
      const next = locationState();
      setView(next.view);
      setTicker(next.ticker);
      setStatus(next.ticker ? "loading" : "idle");
    }
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  useEffect(() => {
    if (view !== "discover") return;
    const controller = new AbortController();
    setDiscoverStatus("loading");
    setDiscoverData(null);
    setDiscoverError("");
    getDiscoverData(discoverSide, controller.signal)
      .then((nextData) => {
        setDiscoverData(nextData);
        setDiscoverStatus("ready");
      })
      .catch((reason) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setDiscoverStatus("error");
        setDiscoverError(reason instanceof Error ? reason.message : "Market activity is unavailable");
      });
    return () => controller.abort();
  }, [view, discoverSide, discoverRetryVersion]);

  useEffect(() => {
    if (view !== "research" || !ticker) return;
    const controller = new AbortController();
    setStatus("loading");
    setError("");
    getChartData(ticker, "5y", controller.signal)
      .then((nextData) => {
        setData(nextData);
        setStatus("ready");
        const url = new URL(window.location.href);
        url.searchParams.delete("view");
        url.searchParams.set("ticker", nextData.ticker);
        window.history.replaceState({}, "", url);
      })
      .catch((reason) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setStatus("error");
        setError(reason instanceof Error ? reason.message : "This filing history could not be loaded");
    });
    return () => controller.abort();
  }, [view, ticker, retryVersion]);

  function pushLocation(nextView: AppView, nextTicker = "") {
    const url = new URL(window.location.href);
    url.pathname = "/";
    url.search = "";
    if (nextView === "research") {
      if (nextTicker) url.searchParams.set("ticker", nextTicker);
      else url.searchParams.set("view", "research");
    }
    window.history.pushState({}, "", url);
  }

  function openDiscover() {
    if (view === "discover") return;
    setView("discover");
    pushLocation("discover");
  }

  function openResearch() {
    if (view === "research") return;
    setView("research");
    setStatus(ticker ? "loading" : "idle");
    pushLocation("research", ticker);
  }

  function selectTicker(nextTicker: string) {
    const normalized = nextTicker.trim().toUpperCase();
    if (!normalized) return;
    const sameResearch = view === "research" && normalized === ticker;
    if (sameResearch) {
      setStatus("loading");
      setRetryVersion((version) => version + 1);
      return;
    }
    setView("research");
    setTicker(normalized);
    setStatus("loading");
    pushLocation("research", normalized);
  }

  const researchHref = ticker ? `/?ticker=${encodeURIComponent(ticker)}` : "/?view=research";

  return (
    <div className="app-shell">
      <header className="site-header">
        <a
          className="wordmark"
          href="/"
          aria-label="Disclosed — open Discover"
          onClick={(event) => handleClientNavigation(event, openDiscover)}
        >
          <BrandMark />
          <strong>Disclosed</strong>
        </a>

        <nav className="global-nav" aria-label="Primary navigation">
          <a
            href="/"
            aria-current={view === "discover" ? "page" : undefined}
            onClick={(event) => handleClientNavigation(event, openDiscover)}
          >
            Discover
          </a>
          <a
            href={researchHref}
            aria-current={view === "research" ? "page" : undefined}
            onClick={(event) => handleClientNavigation(event, openResearch)}
          >
            Research
          </a>
        </nav>

        <SearchBox
          onSelect={selectTicker}
          currentTicker={view === "research" ? ticker : undefined}
          placeholder="Ticker or company"
          submitLabel="Research"
        />
      </header>

      {view === "discover" && (
        <Discover
          data={discoverData}
          status={discoverStatus}
          error={discoverError}
          side={discoverSide}
          onSideChange={setDiscoverSide}
          onOpenTicker={selectTicker}
          onRetry={() => setDiscoverRetryVersion((version) => version + 1)}
        />
      )}

      {view === "research" && status === "idle" && <EmptyState onSelect={selectTicker} />}
      {view === "research" && status === "loading" && <LoadingState ticker={ticker} />}

      {view === "research" && status === "error" && (
        <main className="error-state" role="alert">
          <span>{ticker}</span>
          <h1>This research desk could not be loaded.</h1>
          <p>{error}</p>
          <div>
            <button type="button" onClick={() => setRetryVersion((version) => version + 1)}>Try again</button>
            <p>Check the ticker or wait for the price and filing sources to recover.</p>
          </div>
        </main>
      )}

      {view === "research" && data && status === "ready" && (
        <Suspense fallback={<LoadingState ticker={data.ticker} />}>
          <ResearchDesk data={data} filter={filter} onFilterChange={setFilter} />
        </Suspense>
      )}
    </div>
  );
}
