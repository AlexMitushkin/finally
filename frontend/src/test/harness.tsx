/**
 * Shared test harness: renders components inside the real providers, with the
 * network and the SSE stream mocked. Nothing here touches a live backend.
 */

import { render, type RenderResult } from "@testing-library/react";
import { vi } from "vitest";
import type { ReactNode } from "react";
import { MarketDataProvider } from "@/hooks/useMarketData";
import { TradingDataProvider } from "@/hooks/useTradingData";
import type { Portfolio, Snapshot, WatchlistItem } from "@/lib/types";

/** A no-op EventSource so providers mount without a real stream. */
export class SilentEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  readyState = SilentEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {}
  close() {
    this.readyState = SilentEventSource.CLOSED;
  }
}

export function installSilentEventSource() {
  vi.stubGlobal("EventSource", SilentEventSource);
}

export const samplePortfolio: Portfolio = {
  cash_balance: 8234.5,
  positions: [
    {
      ticker: "AAPL",
      quantity: 10,
      avg_cost: 190.12,
      current_price: 193.4,
      market_value: 1934,
      unrealized_pnl: 32.8,
      unrealized_pnl_percent: 1.725,
    },
    {
      ticker: "TSLA",
      quantity: 4,
      avg_cost: 250,
      current_price: 240,
      market_value: 960,
      unrealized_pnl: -40,
      unrealized_pnl_percent: -4,
    },
  ],
  positions_value: 2894,
  total_value: 11128.5,
  total_unrealized_pnl: -7.2,
  total_unrealized_pnl_percent: -0.24,
  starting_cash: 10000,
};

export const sampleWatchlist: WatchlistItem[] = [
  {
    ticker: "AAPL",
    price: 193.4,
    previous_price: 193.1,
    change: 0.3,
    change_percent: 0.155,
    direction: "up",
    open_price: 190, // 193.40 vs 190.00 -> +1.79% on the day
    added_at: "2026-07-12T10:00:00Z",
  },
  {
    ticker: "TSLA",
    price: 240,
    previous_price: 242,
    change: -2,
    change_percent: -0.826,
    direction: "down",
    open_price: 250, // 240.00 vs 250.00 -> -4.00% on the day
    added_at: "2026-07-12T10:00:00Z",
  },
];

export const sampleSnapshots: Snapshot[] = [
  { total_value: 10000, recorded_at: "2026-07-12T10:00:00Z" },
  { total_value: 10120, recorded_at: "2026-07-12T10:00:30Z" },
  { total_value: 11128.5, recorded_at: "2026-07-12T10:01:00Z" },
];

/** A jsonful Response, the way the real fetch would give it to us. */
export function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: "",
    json: async () => body,
  } as Response;
}

/**
 * Route mocked fetch by URL, so a component under test sees a realistic backend.
 * Unlisted routes 404 — which is exactly how the chat endpoints behave today.
 */
export interface MockBackend {
  portfolio?: Portfolio;
  watchlist?: WatchlistItem[];
  snapshots?: Snapshot[];
}

export function mockFetch(backend: MockBackend = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url.includes("/api/portfolio/history")) {
      return jsonResponse({ snapshots: backend.snapshots ?? [] });
    }
    if (url.includes("/api/portfolio") && method === "GET") {
      return jsonResponse(backend.portfolio ?? samplePortfolio);
    }
    if (url.includes("/api/watchlist") && method === "GET") {
      return jsonResponse({ watchlist: backend.watchlist ?? sampleWatchlist });
    }
    return jsonResponse({ detail: "Not Found" }, 404);
  });

  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function renderApp(ui: ReactNode): RenderResult {
  return render(
    <MarketDataProvider>
      <TradingDataProvider>{ui}</TradingDataProvider>
    </MarketDataProvider>,
  );
}
