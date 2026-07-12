"use client";

/**
 * Positions table. This is also the heatmap's TABLE VIEW TWIN — every value the
 * treemap encodes in color is available here as text, so nothing is gated behind
 * a hover or a hue (dataviz accessibility rule).
 */

import {
  directionGlyph,
  formatCurrency,
  formatPrice,
  formatQuantity,
  formatSignedCurrency,
  formatSignedPercent,
} from "@/lib/format";
import { usePriceFlash, flashClass } from "@/hooks/usePriceFlash";
import { useTradingData } from "@/hooks/useTradingData";
import { polarityColor } from "@/lib/viz";
import type { LivePortfolio, LivePosition } from "@/lib/portfolio";

function PositionRow({ position }: { position: LivePosition }) {
  const { selectTicker, selectedTicker } = useTradingData();
  const flash = usePriceFlash(position.live_price);
  const color = polarityColor(position.unrealized_pnl);
  const selected = selectedTicker === position.ticker;

  return (
    <tr
      data-testid={`position-row-${position.ticker}`}
      onClick={() => selectTicker(position.ticker)}
      className={`cursor-pointer border-t border-edge/60 transition-colors ${
        selected ? "bg-hover" : "hover:bg-raised/50"
      }`}
    >
      <td className="py-1.5 pl-3 pr-2 font-semibold text-ink">{position.ticker}</td>
      <td className="tnum px-2 py-1.5 text-right text-ink-secondary">
        {formatQuantity(position.quantity)}
      </td>
      <td className="tnum px-2 py-1.5 text-right text-ink-secondary">
        {formatPrice(position.avg_cost)}
      </td>
      <td
        className={`tnum flash-cell px-2 py-1.5 text-right font-medium text-ink ${flashClass(flash)}`}
      >
        {formatPrice(position.live_price)}
      </td>
      <td className="tnum px-2 py-1.5 text-right text-ink-secondary">
        {formatCurrency(position.market_value)}
      </td>
      <td className="tnum px-2 py-1.5 text-right font-medium" style={{ color }}>
        {formatSignedCurrency(position.unrealized_pnl)}
      </td>
      <td className="tnum py-1.5 pl-2 pr-3 text-right font-medium" style={{ color }}>
        <span aria-hidden className="mr-0.5 text-[9px]">
          {directionGlyph(position.unrealized_pnl)}
        </span>
        {formatSignedPercent(position.unrealized_pnl_percent)}
      </td>
    </tr>
  );
}

const HEADERS = [
  { key: "ticker", label: "Symbol", align: "text-left" },
  { key: "qty", label: "Qty", align: "text-right" },
  { key: "avg", label: "Avg cost", align: "text-right" },
  { key: "last", label: "Last", align: "text-right" },
  { key: "value", label: "Value", align: "text-right" },
  { key: "pnl", label: "Unreal. P&L", align: "text-right" },
  { key: "pct", label: "%", align: "text-right" },
] as const;

export function PositionsTable({ portfolio }: { portfolio: LivePortfolio }) {
  const { positions } = portfolio;
  const totalColor = polarityColor(portfolio.total_unrealized_pnl);

  return (
    <section className="panel" aria-label="Positions">
      <header className="flex items-baseline justify-between border-b border-edge px-3 py-2">
        <h2 className="panel-title">Positions</h2>
        <div className="flex items-baseline gap-3">
          <span className="text-[10px] text-ink-muted">
            {positions.length} {positions.length === 1 ? "holding" : "holdings"}
          </span>
          <span style={{ color: totalColor }} className="tnum text-[11px] font-medium">
            {formatSignedCurrency(portfolio.total_unrealized_pnl)}
          </span>
        </div>
      </header>

      <div className="scroll-thin min-h-0 flex-1 overflow-auto">
        {positions.length === 0 ? (
          <p className="px-3 py-8 text-center text-[11px] text-ink-muted">
            No open positions. Use the trade bar below to buy.
          </p>
        ) : (
          <table className="w-full border-collapse text-[12px]">
            <caption className="sr-only">
              Open positions with quantity, average cost, live price and unrealized profit
              and loss
            </caption>
            <thead className="sticky top-0 z-10 bg-panel">
              <tr className="text-[9px] uppercase tracking-wider text-ink-muted">
                {HEADERS.map((h) => (
                  <th
                    key={h.key}
                    scope="col"
                    className={`px-2 py-1.5 font-semibold first:pl-3 last:pr-3 ${h.align}`}
                  >
                    {h.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <PositionRow key={p.ticker} position={p} />
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
