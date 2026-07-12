"use client";

/**
 * App data store: portfolio, watchlist, P&L history, and the trade action.
 *
 * One provider owns all backend-derived state so a trade can refresh the
 * portfolio, the history and the watchlist in one place, and every panel sees
 * the update at once (CONTRACTS: "after a trade, refetch the portfolio").
 *
 * Every load path is failure-tolerant: if the backend is absent, we hold an
 * `offline` flag and each panel renders an empty state instead of crashing.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, api } from "@/lib/api";
import type { Portfolio, Snapshot, TradeSide, WatchlistItem } from "@/lib/types";

export interface TradingData {
  portfolio: Portfolio | null;
  watchlist: WatchlistItem[];
  history: Snapshot[];
  /** True until the first portfolio+watchlist load settles (success or failure). */
  loading: boolean;
  /** Set when the backend cannot be reached at all. Panels show empty states. */
  offline: boolean;
  selectedTicker: string | null;
  selectTicker: (ticker: string) => void;
  refresh: () => Promise<void>;
  /** Executes a market order, then refreshes portfolio + history. Throws ApiError. */
  trade: (ticker: string, side: TradeSide, quantity: number) => Promise<void>;
  addTicker: (ticker: string) => Promise<void>;
  removeTicker: (ticker: string) => Promise<void>;
}

const TradingDataContext = createContext<TradingData | null>(null);

export function TradingDataProvider({ children }: { children: ReactNode }) {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [history, setHistory] = useState<Snapshot[]>([]);
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);

  const load = useCallback(async () => {
    const results = await Promise.allSettled([
      api.getPortfolio(),
      api.getWatchlist(),
      api.getHistory(),
    ]);
    const [p, w, h] = results;

    if (p.status === "fulfilled") setPortfolio(p.value);
    if (w.status === "fulfilled") setWatchlist(w.value);
    if (h.status === "fulfilled") setHistory(h.value);

    // Offline only when we couldn't reach the server at all (status 0), not when
    // an endpoint 404s or 400s — those are live-backend conditions.
    const unreachable = results.some(
      (r) => r.status === "rejected" && r.reason instanceof ApiError && r.reason.isOffline,
    );
    setOffline(unreachable);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Default the main chart to the first watchlist ticker once it loads.
  useEffect(() => {
    if (selectedTicker === null && watchlist.length > 0 && watchlist[0]) {
      setSelectedTicker(watchlist[0].ticker);
    }
  }, [watchlist, selectedTicker]);

  const trade = useCallback(
    async (ticker: string, side: TradeSide, quantity: number) => {
      const res = await api.trade(ticker, side, quantity);
      // The trade response carries the post-trade portfolio — apply it immediately
      // so cash/positions/heatmap update without waiting for a round trip.
      setPortfolio(res.portfolio);
      // The snapshot the backend records at execution time needs a fetch.
      try {
        setHistory(await api.getHistory());
      } catch {
        // A stale P&L chart is not worth failing a successful trade over.
      }
    },
    [],
  );

  const addTicker = useCallback(async (ticker: string) => {
    const item = await api.addTicker(ticker);
    setWatchlist((prev) =>
      prev.some((w) => w.ticker === item.ticker) ? prev : [...prev, item],
    );
  }, []);

  const removeTicker = useCallback(
    async (ticker: string) => {
      await api.removeTicker(ticker);
      const upper = ticker.toUpperCase();
      setWatchlist((prev) => prev.filter((w) => w.ticker !== upper));
      setSelectedTicker((cur) => (cur === upper ? null : cur));
    },
    [],
  );

  const selectTicker = useCallback((ticker: string) => {
    setSelectedTicker(ticker.toUpperCase());
  }, []);

  const value = useMemo<TradingData>(
    () => ({
      portfolio,
      watchlist,
      history,
      loading,
      offline,
      selectedTicker,
      selectTicker,
      refresh: load,
      trade,
      addTicker,
      removeTicker,
    }),
    [
      portfolio,
      watchlist,
      history,
      loading,
      offline,
      selectedTicker,
      selectTicker,
      load,
      trade,
      addTicker,
      removeTicker,
    ],
  );

  return <TradingDataContext.Provider value={value}>{children}</TradingDataContext.Provider>;
}

export function useTradingData(): TradingData {
  const ctx = useContext(TradingDataContext);
  if (!ctx) {
    throw new Error("useTradingData must be used inside a TradingDataProvider");
  }
  return ctx;
}
