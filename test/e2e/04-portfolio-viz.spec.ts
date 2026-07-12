/**
 * Portfolio visualizations (PLAN §12): the heatmap renders tiles coloured by
 * P&L, and the P&L chart has data points.
 *
 * Both panels are empty by design on a flat book, so this spec buys a position,
 * asserts the charts populate, and then sells it back.
 *
 * The P&L chart needs >= 2 points (PnlChart.tsx bails below that). It gets them:
 * the backend writes a portfolio_snapshot at execution time (verified against
 * the running API — GET /api/portfolio/history returns a snapshot immediately
 * after a trade), and the chart appends the live total as the right-hand edge.
 */

import { expect, test } from "@playwright/test";
import {
  heatmapPanel,
  openTerminal,
  pnlChartPanel,
  positionRow,
  submitTrade,
} from "./helpers";

const TICKER = "MSFT";

test.describe("portfolio visualizations", () => {
  test("heatmap and P&L chart populate once a position is held", async ({ page }) => {
    await openTerminal(page, TICKER);

    // --- Empty states first: this is what a flat book looks like ------------
    await expect(heatmapPanel(page)).toContainText("No open positions");

    // --- Buy, and the visuals come alive ------------------------------------
    await submitTrade(page, "buy", TICKER, 2);
    await expect(positionRow(page, TICKER)).toBeVisible();

    // Heatmap: a Recharts <Treemap> renders an SVG whose tiles carry a direct
    // label with the ticker (PortfolioHeatmap.tsx draws <text> per tile), so we
    // assert on the label rather than on a colour.
    const heatmap = heatmapPanel(page);
    await expect(heatmap.locator("svg")).toBeVisible();
    await expect(heatmap.locator("svg text").filter({ hasText: TICKER })).toBeVisible();
    await expect(heatmap).not.toContainText("No open positions");
    // The diverging scale legend only renders when there are tiles.
    await expect(heatmap).toContainText("%");

    // P&L chart: the snapshot recorded at execution + the live edge = a line.
    const pnl = pnlChartPanel(page);
    await expect(pnl).not.toContainText("No snapshots yet", { timeout: 30_000 });
    await expect(pnl.locator("svg")).toBeVisible();
    // An <Area> layer means real plotted points, not just empty axes.
    await expect(pnl.locator("svg .recharts-area")).toHaveCount(1);

    // The starting-cash reference line is the "am I up or down?" baseline.
    await expect(pnl).toContainText("start");

    // --- Restore the book ---------------------------------------------------
    await submitTrade(page, "sell", TICKER, 2);
    await expect(positionRow(page, TICKER)).toHaveCount(0);
    await expect(heatmapPanel(page)).toContainText("No open positions");
  });

  test("heatmap sizes several positions and the positions table mirrors them", async ({
    page,
  }) => {
    await openTerminal(page);

    await submitTrade(page, "buy", "AAPL", 2);
    await submitTrade(page, "buy", "GOOGL", 1);

    const heatmap = heatmapPanel(page);
    await expect(heatmap.locator("svg text").filter({ hasText: "AAPL" })).toBeVisible();
    await expect(heatmap.locator("svg text").filter({ hasText: "GOOGL" })).toBeVisible();

    // The positions table is the heatmap's table-view twin: every position the
    // treemap draws must also be readable as text (nothing gated behind a hue).
    await expect(positionRow(page, "AAPL")).toBeVisible();
    await expect(positionRow(page, "GOOGL")).toBeVisible();

    await submitTrade(page, "sell", "AAPL", 2);
    await submitTrade(page, "sell", "GOOGL", 1);
    await expect(positionRow(page, "AAPL")).toHaveCount(0);
    await expect(positionRow(page, "GOOGL")).toHaveCount(0);
  });
});
