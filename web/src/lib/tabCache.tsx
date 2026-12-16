import { createContext, useContext, useState, type ReactNode } from "react";
import { todayEastern } from "./format";
import type { Indicator } from "./market";
import type { OptionChain, OptionSide } from "../features/options/options";
import type { Scan, ScreenState } from "../features/screener/screener";
import type { BacktestSession } from "../features/backtest/useBacktest";
import type { Price } from "../features/backtest/simulate";
import type { StudySetup } from "../features/signals/signalPresets";

export type Release = {date: string; time_et: string | null; title: string; source_url: string};
export type Schedule = {events: Release[]; unavailable_sources?: string[]};
type SavedChain = { data: OptionChain & { expiry: string }; received: number; isDefault: boolean };
export type CryptoPreview = { series: Indicator; high_52w: number | null; high_all: number | null };

// Match the foreground cooldown in pollVisible, including across tab changes.
export const recentlyLoaded = (received: number) => Date.now() >= received && Date.now() - received < 60_000;

class TabCache {
  study?: StudySetup;
  backtest?: BacktestSession;
  readonly importedPrices = new Map<string, Price[]>();
  treasury?: { rates: Price[]; received: number };
  screener?: { data: Scan; received: number };
  screenState?: ScreenState;
  readonly crypto = new Map<string, { data: CryptoPreview; received: number; revision: number }>();
  readonly histories = new Map<string, { snapshot: string; series: Indicator }>();
  calendar?: { data: Schedule; received: number; revision: number; day: string };
  private chains: SavedChain[] = [];

  chain(ticker: string, side: OptionSide, expiry: string) {
    const today = todayEastern();
    return this.chains.find(({ data, received, isDefault }) =>
      data.ticker === ticker && data.side === side && (expiry ? data.expiry === expiry : isDefault)
      && received <= Date.now() && Date.now() - received < 15 * 60_000
      && todayEastern(new Date(received)) === today);
  }

  remember(data: OptionChain, requested: string) {
    const isDefault = !requested || this.chain(data.ticker, data.side, requested)?.isDefault === true;
    this.chains = this.chains.filter(entry => {
      const prior = entry.data;
      if (prior.ticker !== data.ticker || prior.side !== data.side) return true;
      if (prior.expiry === data.expiry || (isDefault && entry.isDefault)) return false;
      return !data.expirations.length || data.expirations.includes(prior.expiry);
    });
    // Only the server knows the cutoff on expiration day, including early closes.
    if (data.rows.length && data.expiry && data.expiry > todayEastern()) {
      this.chains.unshift({ data: { ...data, expiry: data.expiry }, received: Date.now(), isDefault });
      if (this.chains.length > 8) this.chains.pop();
    }
  }
}

const CacheContext = createContext<TabCache | null>(null);

// The cache lives only as long as this App. Neither quotes nor schedules go to disk.
export function TabCacheProvider({ children }: { children: ReactNode }) {
  const [cache] = useState(() => new TabCache());
  return <CacheContext.Provider value={cache}>{children}</CacheContext.Provider>;
}

export function useTabCache() {
  const shared = useContext(CacheContext);
  const [cache] = useState(() => shared ?? new TabCache());
  return cache;
}
