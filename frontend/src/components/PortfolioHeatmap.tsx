"use client";

/**
 * Portfolio heatmap — a treemap, sized by weight, colored by P&L.
 *
 * dataviz decisions:
 *  - This is a DIVERGING encoding (polarity around a zero baseline): two hues
 *    plus a neutral gray midpoint, equal steps per arm. Green/red is the domain
 *    convention and is mandated by the spec; it is also the pair we VALIDATED —
 *    #1baf7a / #e5484d separate at CVD ΔE 21.5, well past the >= 12 target.
 *  - Secondary encoding regardless: every tile carries a direct label with the
 *    ticker, a ▲/▼ glyph and the signed P&L %. So identity never rests on hue
 *    alone, and the tile is readable in grayscale.
 *  - Label ink is chosen by the FILL's luminance (inkOn), so a bright green tile
 *    gets dark ink and never fails contrast.
 *  - Labels are measured before they are drawn: a tile too small for its text
 *    shows fewer lines, or none, rather than clipping. The positions table is
 *    this chart's table-view twin, so nothing is gated behind a hover.
 *  - A scale legend is present, because a continuous color scale without one is
 *    unreadable.
 */

import { ResponsiveContainer, Tooltip, Treemap, type TooltipProps } from "recharts";
import { TooltipRow, TooltipShell } from "@/components/charts/ChartTooltip";
import {
  directionGlyph,
  formatCurrency,
  formatSignedCurrency,
  formatSignedPercent,
} from "@/lib/format";
import { HEATMAP_SCALE_MAX, heatmapFill, inkOn } from "@/lib/viz";
import type { LivePortfolio, LivePosition } from "@/lib/portfolio";

interface TileDatum {
  name: string;
  /** Treemap area = portfolio weight, via market value. */
  size: number;
  pnl: number;
  pnlPercent: number;
  weight: number;
  price: number;
  quantity: number;
}

export function buildTiles(positions: LivePosition[]): TileDatum[] {
  return positions
    .filter((p) => p.market_value > 0)
    .map((p) => ({
      name: p.ticker,
      size: p.market_value,
      pnl: p.unrealized_pnl,
      pnlPercent: p.unrealized_pnl_percent,
      weight: p.weight,
      price: p.live_price,
      quantity: p.quantity,
    }));
}

/** Recharts hands the tile content every field of the datum plus its geometry. */
interface TileProps extends Partial<TileDatum> {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
}

function Tile(props: TileProps) {
  const { x = 0, y = 0, width = 0, height = 0, name, pnlPercent } = props;
  if (width <= 0 || height <= 0 || !name) return null;

  const pnl = pnlPercent ?? 0;
  const fill = heatmapFill(pnl);
  const ink = inkOn(fill);

  // Measure before drawing. Never clip a label to make it "fit".
  const canFitTicker = width > 38 && height > 20;
  const canFitPnl = width > 52 && height > 34;

  return (
    <g>
      {/*
       * The 2px surface gap between tiles is the separator — never a border
       * stroke around the mark. Inset the rect by 1px on each side to make it.
       */}
      <rect
        x={x + 1}
        y={y + 1}
        width={Math.max(0, width - 2)}
        height={Math.max(0, height - 2)}
        fill={fill}
        rx={3}
      />
      {canFitTicker ? (
        <text
          x={x + width / 2}
          y={canFitPnl ? y + height / 2 - 6 : y + height / 2}
          textAnchor="middle"
          dominantBaseline="middle"
          fill={ink}
          fontSize={Math.min(13, Math.max(10, width / 6))}
          fontWeight={600}
        >
          {name}
        </text>
      ) : null}
      {canFitPnl ? (
        <text
          x={x + width / 2}
          y={y + height / 2 + 9}
          textAnchor="middle"
          dominantBaseline="middle"
          fill={ink}
          fontSize={10}
          opacity={0.9}
        >
          {`${directionGlyph(pnl)} ${formatSignedPercent(pnl, 1)}`}
        </text>
      ) : null}
    </g>
  );
}

function HeatmapTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const tile = payload[0]?.payload as TileDatum | undefined;
  if (!tile?.name) return null;

  return (
    <TooltipShell>
      <div className="mb-1 text-[11px] font-semibold text-ink">{tile.name}</div>
      <div className="space-y-0.5 text-[10px]">
        <TooltipRow label="Market value" value={formatCurrency(tile.size)} />
        <TooltipRow label="Weight" value={`${(tile.weight * 100).toFixed(1)}%`} />
        <TooltipRow
          label="Unrealized"
          value={`${formatSignedCurrency(tile.pnl)} (${formatSignedPercent(tile.pnlPercent)})`}
          color={heatmapFill(tile.pnlPercent)}
        />
      </div>
    </TooltipShell>
  );
}

/** The diverging scale legend — required for a continuous color encoding. */
function ScaleLegend() {
  const stops = [-HEATMAP_SCALE_MAX, -4, -1.5, 0, 1.5, 4, HEATMAP_SCALE_MAX];
  return (
    <div className="flex items-center gap-1.5 px-3 py-1.5">
      <span className="text-[9px] text-ink-muted">−{HEATMAP_SCALE_MAX}%</span>
      <div className="flex h-1.5 flex-1 overflow-hidden rounded-full">
        {stops.map((s) => (
          <div key={s} className="h-full flex-1" style={{ backgroundColor: heatmapFill(s) }} />
        ))}
      </div>
      <span className="text-[9px] text-ink-muted">+{HEATMAP_SCALE_MAX}%</span>
    </div>
  );
}

export function PortfolioHeatmap({ portfolio }: { portfolio: LivePortfolio }) {
  const tiles = buildTiles(portfolio.positions);

  return (
    <section className="panel" aria-label="Portfolio heatmap">
      <header className="flex items-baseline justify-between border-b border-edge px-3 py-2">
        <h2 className="panel-title">Allocation · P&amp;L</h2>
        <span className="text-[10px] text-ink-muted">sized by weight</span>
      </header>

      <div className="min-h-0 flex-1 p-1.5">
        {tiles.length === 0 ? (
          <div className="flex h-full items-center justify-center px-4 text-center text-[11px] text-ink-muted">
            No open positions. Buy something to populate the heatmap.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <Treemap
              data={tiles}
              dataKey="size"
              // A near-square aspect keeps tiles readable enough to hold labels.
              aspectRatio={4 / 3}
              stroke="none"
              isAnimationActive={false}
              content={<Tile />}
            >
              <Tooltip content={<HeatmapTooltip />} isAnimationActive={false} />
            </Treemap>
          </ResponsiveContainer>
        )}
      </div>

      {tiles.length > 0 ? <ScaleLegend /> : null}
    </section>
  );
}
