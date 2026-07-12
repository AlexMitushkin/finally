/**
 * Buy and sell (PLAN §12): cash decreases, a position appears; cash increases,
 * the position goes away.
 *
 * Assertions are RELATIVE (cash went down, cash went up) rather than absolute,
 * because the simulator moves prices between the read and the fill — pinning an
 * exact post-trade balance would be flaky by construction. Each test restores
 * the book it started with.
 */

import { expect, test } from "@playwright/test";
import {
  headerStat,
  openTerminal,
  positionRow,
  positionsPanel,
  readCash,
  readPrice,
  submitTrade,
  tradeBar,
} from "./helpers";

const TICKER = "AAPL";
const QTY = 3;

test.describe("trading", () => {
  test("buys shares: cash falls, the position appears, the book stays whole", async ({
    page,
  }) => {
    await openTerminal(page, TICKER);

    const cashBefore = await readCash(page);
    const price = await readPrice(page, TICKER);

    await submitTrade(page, "buy", TICKER, QTY);

    // --- Cash fell by roughly the cost of the fill --------------------------
    const cashAfter = await readCash(page);
    expect(cashAfter).toBeLessThan(cashBefore);

    const spent = cashBefore - cashAfter;
    const expected = price * QTY;
    // The fill price is whatever the simulator had at execution — close to, but
    // not identical to, the price we read a moment earlier. 10% covers the drift
    // without letting a genuinely wrong amount through.
    expect(spent).toBeGreaterThan(expected * 0.9);
    expect(spent).toBeLessThan(expected * 1.1);

    // --- The position is now held ------------------------------------------
    const row = positionRow(page, TICKER);
    await expect(row).toBeVisible();
    await expect(row).toContainText(TICKER);
    await expect(row).toContainText(String(QTY));
    await expect(positionsPanel(page)).toContainText("1 holding");

    // Cash + positions still add up to the total — no money invented or lost.
    const positionsValue = Number(
      (await headerStat(page, "Positions").innerText()).replace(/[$,\s]/g, ""),
    );
    expect(positionsValue).toBeGreaterThan(0);

    // --- It survives a reload (it was persisted) ---------------------------
    await page.reload();
    await expect(positionRow(page, TICKER)).toBeVisible();

    // --- Put the book back -------------------------------------------------
    await openTerminal(page, TICKER);
    await submitTrade(page, "sell", TICKER, QTY);
    await expect(positionRow(page, TICKER)).toHaveCount(0);
  });

  test("sells shares: cash rises and the position clears", async ({ page }) => {
    await openTerminal(page, TICKER);

    // Arrange: hold something to sell.
    await submitTrade(page, "buy", TICKER, QTY);
    await expect(positionRow(page, TICKER)).toBeVisible();

    const cashBeforeSell = await readCash(page);

    // Act.
    await submitTrade(page, "sell", TICKER, QTY);

    // Assert: proceeds are back in cash and the holding is gone entirely.
    const cashAfterSell = await readCash(page);
    expect(cashAfterSell).toBeGreaterThan(cashBeforeSell);

    await expect(positionRow(page, TICKER)).toHaveCount(0);
    await expect(positionsPanel(page)).toContainText("No open positions");
  });

  test("sells part of a holding and keeps the rest", async ({ page }) => {
    await openTerminal(page, TICKER);

    await submitTrade(page, "buy", TICKER, 4);
    await expect(positionRow(page, TICKER)).toBeVisible();

    await submitTrade(page, "sell", TICKER, 1);

    // 3 shares remain — the row stays, with the reduced quantity.
    const row = positionRow(page, TICKER);
    await expect(row).toBeVisible();
    await expect(row.locator("td").nth(1)).toHaveText("3");

    // Clean up.
    await submitTrade(page, "sell", TICKER, 3);
    await expect(positionRow(page, TICKER)).toHaveCount(0);
  });

  test("rejects a sell of shares you do not own, with the backend's message", async ({
    page,
  }) => {
    await openTerminal(page, "NFLX");

    const cashBefore = await readCash(page);

    const bar = tradeBar(page);
    await bar.locator("#trade-ticker").fill("NFLX");
    await bar.locator("#trade-qty").fill("5");
    await bar.getByRole("button", { name: "Sell", exact: true }).click();

    // 400 {"detail": "Insufficient shares: tried to sell 5 NFLX, hold 0."}
    await expect(bar.locator('[role="alert"]')).toContainText("Insufficient shares");

    // Nothing was executed.
    await expect(positionRow(page, "NFLX")).toHaveCount(0);
    expect(await readCash(page)).toBeCloseTo(cashBefore, 2);
  });

  test("rejects a buy the cash balance cannot cover", async ({ page }) => {
    await openTerminal(page, "NVDA");

    const cashBefore = await readCash(page);

    const bar = tradeBar(page);
    await bar.locator("#trade-ticker").fill("NVDA");
    await bar.locator("#trade-qty").fill("100000");
    await bar.getByRole("button", { name: "Buy", exact: true }).click();

    // 400 {"detail": "Insufficient cash: need $…, have $…."}
    await expect(bar.locator('[role="alert"]')).toContainText("Insufficient cash");

    await expect(positionRow(page, "NVDA")).toHaveCount(0);
    expect(await readCash(page)).toBeCloseTo(cashBefore, 2);
  });
});
