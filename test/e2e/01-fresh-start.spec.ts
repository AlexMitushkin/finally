/**
 * Fresh start (PLAN §12): the default watchlist appears, the book is $10,000 in
 * cash, and prices are streaming.
 *
 * This is the ONE spec that requires a pristine database — it asserts absolute
 * figures. docker-compose.test.yml recreates the app container for every run, so
 * it always gets one. Running it against a server you have already traded on
 * will (correctly) fail. Every other spec asserts *relative* change and is safe
 * against a used book.
 */

import { expect, test } from "@playwright/test";
import {
  DEFAULT_TICKERS,
  STARTING_CASH,
  connectionDot,
  openTerminal,
  positionsPanel,
  priceCell,
  readCash,
  readPrice,
  readTotalValue,
  watchlistRows,
} from "./helpers";

test.describe("fresh start", () => {
  test("streams the default 10-ticker watchlist with a $10,000 book", async ({ page }) => {
    await openTerminal(page);

    // --- The watchlist is seeded with exactly the 10 default tickers ---------
    await expect(watchlistRows(page)).toHaveCount(DEFAULT_TICKERS.length);
    for (const ticker of DEFAULT_TICKERS) {
      await expect(page.getByTestId(`watchlist-row-${ticker}`)).toBeVisible();
    }

    // --- $10,000, all of it cash, nothing held ------------------------------
    expect(await readCash(page)).toBeCloseTo(STARTING_CASH, 2);
    expect(await readTotalValue(page)).toBeCloseTo(STARTING_CASH, 2);
    await expect(positionsPanel(page)).toContainText("No open positions");

    // --- Prices are streaming, not just present -----------------------------
    // Every ticker has a real price...
    for (const ticker of DEFAULT_TICKERS) {
      await expect(priceCell(page, ticker)).not.toHaveText("—");
    }

    // ...and the stream is LIVE: the simulator ticks ~every 500ms, so the number
    // in the cell must actually move. A static price would mean the SSE
    // connection opened but no events are arriving.
    const first = await readPrice(page, "AAPL");
    await expect
      .poll(() => readPrice(page, "AAPL"), {
        timeout: 30_000,
        message: "AAPL price never changed — the SSE stream is not delivering updates",
      })
      .not.toBe(first);
  });

  test("shows a live connection indicator", async ({ page }) => {
    await openTerminal(page);

    const dot = connectionDot(page);
    await expect(dot).toHaveAttribute("data-status", "open");
    // Status is never colour-alone — the label is the secondary encoding.
    await expect(dot).toContainText("Live");
  });

  test("renders every panel of the workstation", async ({ page }) => {
    await openTerminal(page);

    for (const label of [
      "Watchlist",
      "Price chart",
      "Portfolio heatmap",
      "Portfolio value over time",
      "Positions",
      "Trade",
    ]) {
      await expect(page.locator(`section[aria-label="${label}"]`)).toBeVisible();
    }
    await expect(page.locator('aside[aria-label="AI assistant"]')).toBeVisible();

    // The backend is reachable, so the offline banner must NOT be showing.
    // (Asserted on the banner's text, not on getByRole("alert") — Next.js always
    // injects an empty role="alert" route announcer, so a role-count assertion
    // here would fail on a perfectly healthy page.)
    await expect(page.getByText("Cannot reach the FinAlly backend")).toHaveCount(0);
  });
});
