/**
 * Watchlist CRUD (PLAN §12): add a ticker, remove a ticker.
 *
 * Net-zero: whatever this spec adds, it removes again, so the specs that follow
 * see the book they expect.
 *
 * PYPL is used deliberately — it is NOT one of the 10 seeded tickers, and the
 * simulator mints a price for a newly-watched symbol on demand (verified against
 * the running API: POST /api/watchlist {"ticker":"PYPL"} -> 201 with a price).
 */

import { expect, test } from "@playwright/test";
import {
  openTerminal,
  priceCell,
  watchlistPanel,
  watchlistRow,
  watchlistRows,
} from "./helpers";

const NEW_TICKER = "PYPL";

test.describe("watchlist", () => {
  test("adds a ticker, then removes it", async ({ page }) => {
    await openTerminal(page);

    const panel = watchlistPanel(page);
    const before = await watchlistRows(page).count();

    // --- Add ---------------------------------------------------------------
    await panel.locator("#add-ticker").fill(NEW_TICKER);
    await panel.getByRole("button", { name: "Add", exact: true }).click();

    const row = watchlistRow(page, NEW_TICKER);
    await expect(row).toBeVisible();
    await expect(watchlistRows(page)).toHaveCount(before + 1);

    // The new ticker joins the live stream — it must get a real price, not "—".
    await expect(priceCell(page, NEW_TICKER)).not.toHaveText("—", { timeout: 30_000 });

    // The input is cleared on success, ready for the next symbol.
    await expect(panel.locator("#add-ticker")).toHaveValue("");

    // It survives a reload, i.e. it was persisted, not just held in React state.
    await page.reload();
    await expect(watchlistRow(page, NEW_TICKER)).toBeVisible();

    // --- Remove ------------------------------------------------------------
    // The × button is opacity-0 until the row is hovered or focused.
    await watchlistRow(page, NEW_TICKER).hover();
    await page.getByRole("button", { name: `Remove ${NEW_TICKER}` }).click();

    await expect(watchlistRow(page, NEW_TICKER)).toHaveCount(0);
    await expect(watchlistRows(page)).toHaveCount(before);

    // Gone for good, not just hidden client-side.
    await page.reload();
    await expect(watchlistRow(page, NEW_TICKER)).toHaveCount(0);
  });

  test("refuses a duplicate ticker with the backend's message", async ({ page }) => {
    await openTerminal(page);

    const panel = watchlistPanel(page);
    const before = await watchlistRows(page).count();

    // AAPL is already seeded, so this is a duplicate.
    await panel.locator("#add-ticker").fill("AAPL");
    await panel.getByRole("button", { name: "Add", exact: true }).click();

    // 400 {"detail": "AAPL is already in your watchlist."} — surfaced verbatim.
    await expect(panel.locator('[role="alert"]')).toContainText("already in your watchlist");
    await expect(watchlistRows(page)).toHaveCount(before);
  });

  test("selects a ticker for the main chart when its row is clicked", async ({ page }) => {
    await openTerminal(page);

    await watchlistRow(page, "TSLA").click();

    await expect(watchlistRow(page, "TSLA")).toHaveAttribute("data-selected", "true");
    // Selecting a ticker also arms the trade bar with it.
    await expect(page.locator("#trade-ticker")).toHaveValue("TSLA");
    await expect(page.locator('section[aria-label="Price chart"]')).toContainText("TSLA");
  });
});
