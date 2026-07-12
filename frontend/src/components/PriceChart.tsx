"use client";

/**
 * Main price chart for the selected ticker.
 *
 * dataviz decisions:
 *  - ONE series (this ticker's price) => NO legend box; the title names it.
 *  - The series wears the blue value hue, the same one the P&L chart uses,
 *    because both encode "a value over time". Green/red is reserved for polarity.
 *  - 2px line, 10% area wash, hairline SOLID grid one step off the surface.
 *  - Crosshair + tooltip on hover (an HTML chart is interactive by default).
 *  - A single direct end-label (the current price) — never a label per point.
 *  - The y-domain is data-fit with padding, NOT zero-based: intraday price moves
 *    are fractions of a percent and a zero baseline would flatten them to a line.
 */

import { useMemo } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import { TooltipRow, TooltipShell } from "@/components/charts/ChartTooltip";
import { useMarketData } from "@/hooks/useMarketData";
import { useTradingData } from "@/hooks/useTradingData";
import { directionGlyph, formatClock, formatPrice, formatSignedPercent } from "@/lib/format";
import { sessionChangePercent } from "@/lib/series";
import { AXIS_STYLE, MARK, VIZ, polarityColor } from "@/lib/viz";

interface Datum {
  t: number;
  p: number;
}

function PriceTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const point = payload[0]?.payload as Datum | undefined;
  if (!point) return null;

  return (
    <TooltipShell>
      <div className="mb-0.5 text-[10px] text-ink-muted">{formatClock(point.t)}</div>
      <TooltipRow label="Price" value={`$${formatPrice(point.p)}`} color={VIZ.series} />
    </TooltipShell>
  );
}

export function PriceChart() {
  const { selectedTicker } = useTradingData();
  const { history, prices } = useMarketData();

  const data = useMemo<Datum[]>(
    () => (selectedTicker ? (history[selectedTicker] ?? []) : []),
    [history, selectedTicker],
  );

  const tick = selectedTicker ? prices[selectedTicker] : undefined;

  // Fit the domain to the data with a small pad, so real movement is visible.
  const domain = useMemo<[number, number]>(() => {
    if (data.length === 0) return [0, 1];
    const values = data.map((d) => d.p);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = (max - min || max * 0.01 || 1) * 0.15;
    return [min - pad, max + pad];
  }, [data]);

  const last = data.length > 0 ? data[data.length - 1]! : null;
  // Session change — the move the chart below actually plots. Using the
  // tick-over-tick change_percent here would contradict the line.
  const change = sessionChangePercent(data) ?? tick?.change_percent ?? 0;
  const changeColor = polarityColor(change);

  return (
    <section className="panel" aria-label="Price chart">
      <header className="flex items-baseline justify-between border-b border-edge px-3 py-2">
        <div className="flex items-baseline gap-2.5">
          <h2 className="text-sm font-semibold tracking-wide text-ink">
            {selectedTicker ?? "—"}
          </h2>
          {tick ? (
            <>
              {/* Hero-adjacent figure: proportional digits, not tabular. */}
              <span className="text-lg font-semibold text-ink">
                ${formatPrice(tick.price)}
              </span>
              <span style={{ color: changeColor }} className="tnum text-[11px] font-medium">
                <span aria-hidden className="mr-0.5 text-[9px]">
                  {directionGlyph(change)}
                </span>
                {formatSignedPercent(change)}
              </span>
            </>
          ) : (
            <span className="text-[11px] text-ink-muted">awaiting stream…</span>
          )}
        </div>
        <span className="panel-title">Session · live</span>
      </header>

      {/* Container height includes the x-axis band, so the axis is never clipped. */}
      <div className="min-h-0 flex-1 p-2">
        {data.length < 2 ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink-muted">
            {selectedTicker
              ? "Accumulating price history from the live stream…"
              : "Select a ticker from the watchlist."}
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 44, bottom: 4, left: 4 }}>
              <defs>
                <linearGradient id="price-wash" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={VIZ.series} stopOpacity={MARK.areaOpacity * 2.2} />
                  <stop offset="100%" stopColor={VIZ.series} stopOpacity={0} />
                </linearGradient>
              </defs>

              {/* Hairline, SOLID, recessive. Horizontal only — vertical rules add
                  ink without adding information on a time axis. */}
              <CartesianGrid stroke={VIZ.grid} strokeWidth={1} vertical={false} />

              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={formatClock}
                minTickGap={56}
                {...AXIS_STYLE}
              />
              <YAxis
                domain={domain}
                orientation="right"
                width={52}
                tickFormatter={(v: number) => `$${v.toFixed(2)}`}
                {...AXIS_STYLE}
              />

              <Tooltip
                content={<PriceTooltip />}
                cursor={{ stroke: VIZ.inkMuted, strokeWidth: 1 }}
                isAnimationActive={false}
              />

              <Area
                type="linear"
                dataKey="p"
                stroke={VIZ.series}
                strokeWidth={MARK.lineWidth}
                strokeLinecap="round"
                strokeLinejoin="round"
                fill="url(#price-wash)"
                isAnimationActive={false}
                // No dot per point — a marker on every tick is noise at 500ms.
                dot={false}
                activeDot={{
                  r: MARK.dotRadius,
                  fill: VIZ.series,
                  // 2px surface ring keeps the marker legible over the line.
                  stroke: VIZ.surface,
                  strokeWidth: MARK.ringWidth,
                }}
              />

              {/* The ONE direct label: the live end-point. */}
              {last ? (
                <ReferenceDot
                  x={last.t}
                  y={last.p}
                  r={3}
                  fill={VIZ.series}
                  stroke={VIZ.surface}
                  strokeWidth={MARK.ringWidth}
                  isFront
                  label={{
                    value: `$${formatPrice(last.p)}`,
                    position: "right",
                    fill: VIZ.ink,
                    fontSize: 10,
                    offset: 6,
                  }}
                />
              ) : null}
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  );
}
