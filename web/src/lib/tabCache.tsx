import { createContext, useContext, useState, type ReactNode } from "react";
import { todayEastern } from "./format";
import { recentlyLoaded } from "./refresh";
import type { Earnings, Schedule } from "../features/calendar/useCalendar";
import type { HistoryEntry } from "./historyStore";
import type { Indicator } from "./market";
import type { OptionChain, OptionSide } from "../features/options/options";
import type { BacktestSession } from "../features/backtest/useBacktest";
import type { ProjectionSession } from "../features/projection/portfolio";
import type { Price } from "../features/backtest/simulate";
import type { StudySetup } from "../features/signals/signalPresets";
import type { Asset, ScreenState, Snapshot } from "../features/screener/screen";

type SavedChain = { data: OptionChain & { expiry: string }; received: number; isDefault: boolean };
export type CryptoPreview = {
  series: Indicator;
  high_all: number | null;
  high_date?: string | null;
  drawdowns?: number[] | null;
};

class TabCache {
  study?: StudySetup;
  screenerAsset?: Asset;
  readonly universes: Partial<Record<Asset, string>> = {};
  readonly screens: Partial<Record<Asset, ScreenState>> = {};
  readonly snapshots: Partial<Record<Asset, { data: Snapshot; received: number }>> = {};
  backtest?: BacktestSession;
  projection?: ProjectionSession;
  readonly prices = new Map<string, {at: number; prices: Price[]}>();
  treasury?: { rates: Price[]; received: number };
  fedFunds?: { rates: ReadonlyMap<number, number>; received: number; revision: number };
  readonly crypto = new Map<string, { data: CryptoPreview; received: number; revision: number }>();
  readonly histories = new Map<string, HistoryEntry>();
  earnings?: { data: Earnings; day: string };
  calendar?: { data: Schedule; received: number; day: string };
  private chains: SavedChain[] = [];

  chain(ticker: string, side: OptionSide, expiry: string) {
    const today = todayEastern();
    return this.chains.find(({ data, received, isDefault }) =>
      data.ticker === ticker && data.side === side && (expiry ? data.expiry === expiry : isDefault)
      && recentlyLoaded(received, 15 * 60_000)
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
