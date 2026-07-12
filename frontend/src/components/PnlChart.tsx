"use client";

/**
 * Portfolio value over time, from GET /api/portfolio/history.
 *
 * dataviz decisions:
 *  - ONE series => no legend; the panel title names it.
 *  - Same blue value hue as the price chart: both encode "a value over time".
 *    Using green/red here would collide with the polarity channel.
 *  - The YELLOW accent reference line marks starting cash ($10k) — this is
 *    emphasis chrome, not a second data series, which is exactly what yellow is
 *    reserved for. It gives the reader the "am I up or down?" baseline without
 *    a second axis.
 *  - Live right edge: we append the current live total so the line moves with
 *    the market instead of only jumping every 30s when the backend snapshots.
 *  - NOT zero-based: portfolio value hovers around $10k, so a zero baseline
 *    would compress all real movement into a flat line. The reference line
 *    supplies the meaningful baseline instead.
 */

import { useMemo } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import { TooltipRow, TooltipShell } from "@/components/charts/ChartTooltip";
import {
  formatCompactCurrency,
  formatCurrency,
  formatIsoTime,
  formatSignedCurrency,
} from "@/lib/format";
import { AXIS_STYLE, MARK, VIZ, polarityColor } from "@/lib/viz";
import type { LivePortfolio } from "@/lib/portfolio";
import type { Snapshot } from "@/lib/types";

interface Datum {
  t: number;
  value: number;
  label: string;
}

/**
 * Snapshots -> chart data, with the live total appended as the right edge.
 * Pure, so it is unit-tested directly.
 */
export function buildPnlSeries(
  snapshots: Snapshot[],
  liveTotal: number | null,
): Datum[] {
  const points: Datum[] = snapshots
    .map((s) => {
      const time = new Date(s.recorded_at).getTime();
      return {
        t: time,
        value: s.total_value,
        label: formatIsoTime(s.recorded_at),
      };
    })
    .filter((d) => Number.isFinite(d.t))
    .sort((a, b) => a.t - b.t);

  if (liveTotal !== null && Number.isFinite(liveTotal)) {
    points.push({ t: Date.now(), value: liveTotal, label: "now" });
  }
  return points;
}

function PnlTooltip({
  active,
  payload,
  startingCash,
}: TooltipProps<number, string> & { startingCash: number }) {
  if (!active || !payload?.length) return null;
  const point = payload[0]?.payload as Datum | undefined;
  if (!point) return null;

  const delta = point.value - startingCash;

  return (
    <TooltipShell>
      <div className="mb-0.5 text-[10px] text-ink-muted">{point.label}</div>
      <TooltipRow
        label="Total value"
        value={formatCurrency(point.value)}
        color={VIZ.series}
      />
      <TooltipRow label="vs start" value={formatSignedCurrency(delta)} />
    </TooltipShell>
  );
}

export function PnlChart({
  snapshots,
  portfolio,
}: {
  snapshots: Snapshot[];
  portfolio: LivePortfolio;
}) {
  const data = useMemo(
    () => buildPnlSeries(snapshots, portfolio.total_value || null),
    [snapshots, portfolio.total_value],
  );

  const startingCash = portfolio.starting_cash || 0;

  const domain = useMemo<[number, number]>(() => {
    if (data.length === 0) return [0, 1];
    const values = data.map((d) => d.value);
    // Always include the starting-cash baseline so the reference line is on-screen.
    if (startingCash > 0) values.push(startingCash);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = (max - min || max * 0.005 || 1) * 0.2;
    return [min - pad, max + pad];
  }, [data, startingCash]);

  /*
   * Axis ticks must not collapse. A portfolio hovering around $10,000 spans a
   * few dollars, and compact notation renders EVERY tick as "$10K" — four
   * identical labels. So pick the notation from the domain span: exact dollars
   * when the range is tight, compact only when the numbers are genuinely large.
   */
  const tickFormatter = useMemo(() => {
    const span = domain[1] - domain[0];
    if (span < 2000) {
      return (v: number) => `$${Math.round(v).toLocaleString("en-US")}`;
    }
    return (v: number) => formatCompactCurrency(v);
  }, [domain]);

  const returnColor = polarityColor(portfolio.total_return);

  return (
    <section className="panel" aria-label="Portfolio value over time">
      <header className="flex items-baseline justify-between border-b border-edge px-3 py-2">
        <h2 className="panel-title">Portfolio value</h2>
        <span style={{ color: returnColor }} className="tnum text-[11px] font-medium">
          {formatSignedCurrency(portfolio.total_return)}
        </span>
      </header>

      <div className="min-h-0 flex-1 p-2">
        {data.length < 2 ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink-muted">
            No snapshots yet — the backend records portfolio value every 30s.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 4 }}>
              <defs>
                <linearGradient id="pnl-wash" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={VIZ.series} stopOpacity={MARK.areaOpacity * 2.2} />
                  <stop offset="100%" stopColor={VIZ.series} stopOpacity={0} />
                </linearGradient>
              </defs>

              <CartesianGrid stroke={VIZ.grid} strokeWidth={1} vertical={false} />

              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(t: number) =>
                  new Date(t).toLocaleTimeString("en-US", {
                    hour12: false,
                    hour: "2-digit",
                    minute: "2-digit",
                  })
                }
                minTickGap={48}
                {...AXIS_STYLE}
              />
              <YAxis
                domain={domain}
                width={62}
                tickFormatter={tickFormatter}
                {...AXIS_STYLE}
              />

              <Tooltip
                content={<PnlTooltip startingCash={startingCash} />}
                cursor={{ stroke: VIZ.inkMuted, strokeWidth: 1 }}
                isAnimationActive={false}
              />

              {/* Emphasis chrome, not a series: the break-even baseline. */}
              {startingCash > 0 ? (
                <ReferenceLine
                  y={startingCash}
                  stroke={VIZ.accent}
                  strokeWidth={1}
                  strokeOpacity={0.55}
                  label={{
                    value: "start",
                    position: "insideTopLeft",
                    fill: VIZ.inkMuted,
                    fontSize: 9,
                  }}
                />
              ) : null}

              <Area
                type="monotone"
                dataKey="value"
                stroke={VIZ.series}
                strokeWidth={MARK.lineWidth}
                strokeLinecap="round"
                strokeLinejoin="round"
                fill="url(#pnl-wash)"
                isAnimationActive={false}
                dot={false}
                activeDot={{
                  r: MARK.dotRadius,
                  fill: VIZ.series,
                  stroke: VIZ.surface,
                  strokeWidth: MARK.ringWidth,
                }}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  );
}
