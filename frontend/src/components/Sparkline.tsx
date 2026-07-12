"use client";

/**
 * Watchlist sparkline — a micro-mark, not a chart.
 *
 * Hand-rolled SVG rather than Recharts: this renders ~10x per SSE frame and a
 * ResponsiveContainer per row would dominate the render budget. Same design
 * system, same polarity colors.
 *
 * dataviz: no axes, no gridlines, no tooltip — the row already shows the number,
 * so the sparkline carries SHAPE only. Its color is polarity (net move over the
 * window), which is the same encoding used by the price cell and the heatmap.
 */

import { useId } from "react";
import { MARK, VIZ, polarityColor } from "@/lib/viz";
import type { Point } from "@/lib/series";

interface SparklineProps {
  /** Only `p` is read — so a raw SSE buffer or an open-anchored series both fit. */
  points: readonly Point[];
  width?: number;
  height?: number;
  /** Minimum points before we draw. One point is not a line. */
  minPoints?: number;
}

/** Map points to an SVG path. Exported for unit testing. */
export function buildSparklinePath(
  points: readonly Point[],
  width: number,
  height: number,
  pad = 2,
): string {
  if (points.length < 2) return "";

  const values = points.map((p) => p.p);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const innerH = height - pad * 2;

  return points
    .map((point, i) => {
      const x = (i / (points.length - 1)) * width;
      // A flat series sits on the centre line rather than dividing by zero.
      const norm = span === 0 ? 0.5 : (point.p - min) / span;
      const y = pad + (1 - norm) * innerH;
      return `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
}

export function Sparkline({
  points,
  width = 68,
  height = 22,
  minPoints = 2,
}: SparklineProps) {
  const gradientId = useId();

  if (points.length < minPoints) {
    // Progressive fill: before we have a shape, hold the space with a hairline
    // so rows never jump as the stream warms up.
    return (
      <svg width={width} height={height} aria-hidden className="overflow-visible">
        <line
          x1={0}
          y1={height / 2}
          x2={width}
          y2={height / 2}
          stroke={VIZ.grid}
          strokeWidth={1}
        />
      </svg>
    );
  }

  const first = points[0]!.p;
  const last = points[points.length - 1]!.p;
  const color = polarityColor(last - first);
  const path = buildSparklinePath(points, width, height);
  const areaPath = `${path} L${width},${height} L0,${height} Z`;

  return (
    <svg
      width={width}
      height={height}
      role="img"
      aria-label={`Price trend, ${points.length} points`}
      className="overflow-visible"
    >
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity={0.22} />
          <stop offset="100%" stopColor={color} stopOpacity={0} />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${gradientId})`} />
      <path
        d={path}
        fill="none"
        stroke={color}
        strokeWidth={MARK.sparkWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
