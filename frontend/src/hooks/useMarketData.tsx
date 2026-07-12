"use client";

/**
 * The app's ONE EventSource.
 *
 * A single connection to /api/stream/prices feeds every component through this
 * context — the watchlist, the charts, the header, the positions table. Do not
 * open an EventSource anywhere else.
 *
 * Responsibilities:
 *  - parse the ticker-keyed SSE payload (CONTRACTS §5)
 *  - accumulate a per-ticker price history for the sparklines, capped at
 *    MAX_POINTS (oldest dropped) — this is why sparklines fill in progressively
 *  - expose the real EventSource.readyState as a connection status for the dot
 */

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { PRICE_STREAM_URL } from "@/lib/api";
import type { PriceMap, PriceTick } from "@/lib/types";

/** Sparkline history cap, per ticker. Oldest points are dropped. */
export const MAX_POINTS = 120;

export interface PricePoint {
  /** Unix seconds (float), straight from the SSE payload. */
  t: number;
  p: number;
}

export type ConnectionStatus = "connecting" | "open" | "error";

export interface MarketData {
  /** Latest tick per ticker. Empty until the first event arrives. */
  prices: PriceMap;
  /** Per-ticker point history accumulated since page load, capped at MAX_POINTS. */
  history: Record<string, PricePoint[]>;
  status: ConnectionStatus;
  /** Number of SSE events received — handy for tests and debugging. */
  updates: number;
}

const MarketDataContext = createContext<MarketData | null>(null);

/**
 * Parse one SSE `data` payload into a price map.
 * Defensive: a malformed frame must never take the app down, so we drop bad
 * entries rather than throw.
 */
export function parsePriceEvent(raw: string): PriceMap | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return null;
  }

  const out: PriceMap = {};
  for (const [ticker, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof value !== "object" || value === null) continue;
    const tick = value as Partial<PriceTick>;
    if (typeof tick.price !== "number" || !Number.isFinite(tick.price)) continue;
    out[ticker] = {
      ticker: typeof tick.ticker === "string" ? tick.ticker : ticker,
      price: tick.price,
      previous_price:
        typeof tick.previous_price === "number" ? tick.previous_price : tick.price,
      timestamp: typeof tick.timestamp === "number" ? tick.timestamp : Date.now() / 1000,
      change: typeof tick.change === "number" ? tick.change : 0,
      change_percent: typeof tick.change_percent === "number" ? tick.change_percent : 0,
      direction:
        tick.direction === "up" || tick.direction === "down" || tick.direction === "flat"
          ? tick.direction
          : "flat",
    };
  }
  return out;
}

/** Append a point to a capped history buffer, dropping the oldest when full. */
export function appendCapped(
  buffer: PricePoint[] | undefined,
  point: PricePoint,
  max: number = MAX_POINTS,
): PricePoint[] {
  const next = buffer ? [...buffer, point] : [point];
  return next.length > max ? next.slice(next.length - max) : next;
}

export function MarketDataProvider({ children }: { children: ReactNode }) {
  const [prices, setPrices] = useState<PriceMap>({});
  const [history, setHistory] = useState<Record<string, PricePoint[]>>({});
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [updates, setUpdates] = useState(0);
  const sourceRef = useRef<EventSource | null>(null);

  useEffect(() => {
    // Guard: EventSource is absent in SSR and in some test environments.
    if (typeof window === "undefined" || typeof EventSource === "undefined") {
      setStatus("error");
      return;
    }

    const source = new EventSource(PRICE_STREAM_URL);
    sourceRef.current = source;
    setStatus("connecting");

    source.onopen = () => setStatus("open");

    source.onmessage = (event: MessageEvent<string>) => {
      const map = parsePriceEvent(event.data);
      if (!map) return;

      // An open connection that is delivering data is, by definition, open —
      // some browsers fire onmessage before onopen after a reconnect.
      setStatus("open");
      setPrices((prev) => ({ ...prev, ...map }));
      setUpdates((n) => n + 1);

      setHistory((prev) => {
        const next: Record<string, PricePoint[]> = { ...prev };
        for (const tick of Object.values(map)) {
          next[tick.ticker] = appendCapped(prev[tick.ticker], {
            t: tick.timestamp,
            p: tick.price,
          });
        }
        return next;
      });
    };

    // EventSource retries on its own. We surface the state; we never reimplement
    // the retry loop. readyState CLOSED means it gave up; CONNECTING means it is
    // already backing off and will try again.
    source.onerror = () => {
      setStatus(source.readyState === EventSource.CLOSED ? "error" : "connecting");
    };

    return () => {
      source.close();
      sourceRef.current = null;
    };
  }, []);

  const value = useMemo<MarketData>(
    () => ({ prices, history, status, updates }),
    [prices, history, status, updates],
  );

  return <MarketDataContext.Provider value={value}>{children}</MarketDataContext.Provider>;
}

/** Read the live market data. Returns a safe empty state outside a provider. */
export function useMarketData(): MarketData {
  const ctx = useContext(MarketDataContext);
  if (!ctx) {
    return { prices: {}, history: {}, status: "connecting", updates: 0 };
  }
  return ctx;
}

/** Convenience: the live tick for one ticker, or undefined. */
export function usePrice(ticker: string | null): PriceTick | undefined {
  const { prices } = useMarketData();
  return ticker ? prices[ticker] : undefined;
}
