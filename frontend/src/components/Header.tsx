"use client";

/**
 * Header: the hero figure (total portfolio value, live), cash, day P&L, and the
 * connection status dot.
 *
 * dataviz: the hero figure is >= the largest type on the page, in the SAME sans
 * as everything else, with PROPORTIONAL figures (tabular-nums would make it look
 * loose at display size). Exactly one hero per view.
 */

import { useMarketData, type ConnectionStatus } from "@/hooks/useMarketData";
import {
  directionGlyph,
  formatCurrency,
  formatSignedCurrency,
  formatSignedPercent,
} from "@/lib/format";
import { VIZ, polarityColor } from "@/lib/viz";
import type { LivePortfolio } from "@/lib/portfolio";

const STATUS_META: Record<
  ConnectionStatus,
  { color: string; label: string; live: boolean }
> = {
  open: { color: VIZ.gain, label: "Live", live: true },
  connecting: { color: VIZ.accent, label: "Reconnecting", live: false },
  error: { color: VIZ.loss, label: "Disconnected", live: false },
};

export function ConnectionDot({ status }: { status: ConnectionStatus }) {
  const meta = STATUS_META[status];
  return (
    <div
      className="flex items-center gap-1.5"
      data-testid="connection-status"
      data-status={status}
    >
      <span
        aria-hidden
        className={`size-2 rounded-full ${status === "open" ? "dot-live" : ""}`}
        style={{ backgroundColor: meta.color }}
      />
      {/* The label is the secondary encoding — status is never color alone. */}
      <span className="text-[10px] font-medium text-ink-secondary">{meta.label}</span>
      <span className="sr-only" role="status">
        Market data stream: {meta.label}
      </span>
    </div>
  );
}

function Stat({
  label,
  value,
  color,
  sub,
  testId,
}: {
  label: string;
  value: string;
  color?: string;
  sub?: string;
  /** Stable hook for the E2E suite — anchoring on the visible label text is brittle. */
  testId: string;
}) {
  return (
    <div className="flex flex-col border-l border-edge pl-4">
      <span className="panel-title">{label}</span>
      <span
        data-testid={testId}
        className="tnum text-[15px] font-semibold"
        style={color ? { color } : undefined}
      >
        {value}
      </span>
      {sub ? <span className="tnum text-[10px] text-ink-muted">{sub}</span> : null}
    </div>
  );
}

export function Header({ portfolio }: { portfolio: LivePortfolio }) {
  const { status } = useMarketData();
  const returnColor = polarityColor(portfolio.total_return);
  const pnlColor = polarityColor(portfolio.total_unrealized_pnl);

  return (
    <header className="flex shrink-0 items-center gap-5 border-b border-edge bg-panel px-4 py-2.5">
      <div className="flex items-center gap-2.5">
        <span
          aria-hidden
          className="grid size-7 place-items-center rounded font-bold text-ink-on-fill"
          style={{ backgroundColor: VIZ.accent }}
        >
          F
        </span>
        <div className="flex flex-col leading-tight">
          <span className="text-[13px] font-bold tracking-wide text-ink">FinAlly</span>
          <span className="text-[9px] uppercase tracking-[0.14em] text-ink-muted">
            Trading terminal
          </span>
        </div>
      </div>

      {/* HERO FIGURE — one per view, proportional figures, same sans. */}
      <div className="ml-2 flex flex-col border-l border-edge pl-4">
        <span className="panel-title">Total value</span>
        <div className="flex items-baseline gap-2">
          <span
            data-testid="stat-total"
            className="text-2xl font-semibold leading-none text-ink"
          >
            {formatCurrency(portfolio.total_value)}
          </span>
          <span style={{ color: returnColor }} className="tnum text-[11px] font-medium">
            <span aria-hidden className="mr-0.5 text-[9px]">
              {directionGlyph(portfolio.total_return)}
            </span>
            {formatSignedCurrency(portfolio.total_return)} (
            {formatSignedPercent(portfolio.total_return_percent)})
          </span>
        </div>
      </div>

      <Stat
        label="Cash"
        testId="stat-cash"
        value={formatCurrency(portfolio.cash_balance)}
      />
      <Stat
        label="Positions"
        testId="stat-positions"
        value={formatCurrency(portfolio.positions_value)}
        sub={`${portfolio.positions.length} held`}
      />
      <Stat
        label="Unrealized P&L"
        testId="stat-pnl"
        value={formatSignedCurrency(portfolio.total_unrealized_pnl)}
        color={pnlColor}
        sub={formatSignedPercent(portfolio.total_unrealized_pnl_percent)}
      />

      <div className="ml-auto">
        <ConnectionDot status={status} />
      </div>
    </header>
  );
}
