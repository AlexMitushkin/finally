"use client";

/**
 * The workstation layout.
 *
 * Desktop-first, data-dense, full-viewport with no page scroll — panels scroll
 * internally, the way a real terminal behaves.
 *
 *   ┌──────────────────── header (hero value · cash · P&L · status) ─────────┐
 *   ├───────────┬────────────────────────────────┬──────────────────────────┤
 *   │ watchlist │ price chart                    │                          │
 *   │ (spark-   ├───────────────┬────────────────┤  AI copilot              │
 *   │  lines)   │ heatmap       │ P&L chart      │  (collapsible)           │
 *   │           ├───────────────┴────────────────┤                          │
 *   │           │ positions table                │                          │
 *   │           ├────────────────────────────────┤                          │
 *   │           │ trade bar                      │                          │
 *   └───────────┴────────────────────────────────┴──────────────────────────┘
 */

import { useMemo, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { Header } from "@/components/Header";
import { PnlChart } from "@/components/PnlChart";
import { PortfolioHeatmap } from "@/components/PortfolioHeatmap";
import { PositionsTable } from "@/components/PositionsTable";
import { PriceChart } from "@/components/PriceChart";
import { TradeBar } from "@/components/TradeBar";
import { WatchlistPanel } from "@/components/WatchlistPanel";
import { useMarketData } from "@/hooks/useMarketData";
import { useTradingData } from "@/hooks/useTradingData";
import { computeLivePortfolio } from "@/lib/portfolio";

function OfflineBanner() {
  return (
    <div
      role="alert"
      className="flex shrink-0 items-center gap-2 border-b border-loss/30 bg-loss/10 px-4 py-1.5 text-[11px] text-loss"
    >
      <span aria-hidden>⚠</span>
      <span>
        Cannot reach the FinAlly backend. Panels will populate once the server is
        running on this origin.
      </span>
    </div>
  );
}

export function Workstation() {
  const { portfolio, history, offline } = useTradingData();
  const { prices } = useMarketData();
  const [chatOpen, setChatOpen] = useState(true);

  // Live valuation: server positions x streaming prices, recomputed each tick.
  const live = useMemo(
    () => computeLivePortfolio(portfolio, prices),
    [portfolio, prices],
  );

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-page">
      <Header portfolio={live} />
      {offline ? <OfflineBanner /> : null}

      <main className="flex min-h-0 flex-1 gap-2 p-2">
        <div className="w-[300px] shrink-0">
          <WatchlistPanel />
        </div>

        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="min-h-0 flex-[1.35]">
            <PriceChart />
          </div>

          <div className="grid min-h-0 flex-1 grid-cols-2 gap-2">
            <PortfolioHeatmap portfolio={live} />
            <PnlChart snapshots={history} portfolio={live} />
          </div>

          <div className="min-h-0 flex-1">
            <PositionsTable portfolio={live} />
          </div>

          <div className="shrink-0">
            <TradeBar />
          </div>
        </div>

        {chatOpen ? (
          <ChatPanel onCollapse={() => setChatOpen(false)} />
        ) : (
          <button
            type="button"
            onClick={() => setChatOpen(true)}
            aria-label="Open AI assistant"
            className="flex w-9 shrink-0 flex-col items-center justify-center gap-2 rounded-md border border-edge bg-panel text-ink-muted transition-colors hover:border-purple hover:text-ink"
          >
            <span aria-hidden className="text-[13px]">
              ‹
            </span>
            <span
              className="text-[10px] font-semibold uppercase tracking-[0.16em]"
              style={{ writingMode: "vertical-rl" }}
            >
              Copilot
            </span>
          </button>
        )}
      </main>
    </div>
  );
}
