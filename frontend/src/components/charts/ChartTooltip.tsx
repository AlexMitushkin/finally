"use client";

/**
 * The one tooltip used by every chart, so hover reads identically across the
 * price chart, the P&L chart and the heatmap.
 *
 * dataviz rule: a tooltip ENHANCES, never gates. Every value shown here is also
 * reachable elsewhere (the watchlist row, the positions table, the axis).
 */

import type { ReactNode } from "react";

export function TooltipShell({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-md border border-edge-strong bg-page/95 px-2.5 py-1.5 shadow-xl backdrop-blur-sm">
      {children}
    </div>
  );
}

export function TooltipRow({
  label,
  value,
  color,
}: {
  label: string;
  value: string;
  /** A colored dot carries identity — the TEXT never wears the data color. */
  color?: string;
}) {
  return (
    <div className="flex items-center gap-2 whitespace-nowrap">
      {color ? (
        <span
          aria-hidden
          className="size-2 shrink-0 rounded-full"
          style={{ backgroundColor: color }}
        />
      ) : null}
      <span className="text-ink-muted">{label}</span>
      <span className="tnum ml-auto font-medium text-ink">{value}</span>
    </div>
  );
}
