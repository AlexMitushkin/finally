/**
 * SSE resilience (PLAN §12): disconnect and verify reconnection.
 *
 * What is under test is the FRONTEND's promise: `EventSource` retries on its own,
 * and useMarketData surfaces the real readyState as the header's status dot
 * rather than reimplementing a retry loop. The dot is the contract:
 *   data-status = "open" | "connecting" | "error"
 *
 * HOW THE DISCONNECT IS SIMULATED — and why not the two obvious ways.
 *
 *  - `context.setOffline(true)` does NOT work: it stops new requests, but an
 *    already-established SSE connection keeps streaming. Measured against the
 *    real app, the dot stayed "open" for a full 30s while "offline" — a test
 *    written that way passes without ever testing anything.
 *  - `route.fulfill()` with a canned SSE body does not work either: a fulfilled
 *    response is complete the instant it is delivered, so EventSource opens and
 *    hits EOF in the same tick. React only ever paints the resulting
 *    "connecting" state, and the connection is never observably "open".
 *
 * So: the feed is left completely alone while it must be healthy (phases 1 and 3
 * talk to the REAL backend stream, with no interception at all), and is blocked
 * at the network layer only while it must be dead. The recovery in phase 3 is
 * the real prize — nothing reloads the page and nobody clicks anything; the
 * browser's own EventSource retry timer reconnects to the live server.
 */

import { expect, test, type Page } from "@playwright/test";
import {
  connectionDot,
  openTerminal,
  priceCell,
  readCash,
  readPrice,
  watchlistRow,
  watchlistRows,
} from "./helpers";

const STREAM_URL = "**/api/stream/prices*";

/** Cut the price feed: every (re)connection attempt fails at the network layer. */
async function killFeed(page: Page): Promise<void> {
  await page.route(STREAM_URL, (route) => route.abort("connectionfailed"));
  // The live connection is re-established on load, and now it cannot get through.
  await page.reload();
}

/** Give the feed back. No reload — EventSource must find its own way home. */
const restoreFeed = (page: Page): Promise<void> => page.unroute(STREAM_URL);

test.describe("SSE resilience", () => {
  test("reports a dead feed, then reconnects to the live stream unaided", async ({
    page,
  }) => {
    // --- 1. Connected, to the real backend -----------------------------------
    await openTerminal(page);
    const dot = connectionDot(page);
    await expect(dot).toContainText("Live");

    // --- 2. The feed dies ----------------------------------------------------
    await killFeed(page);

    // The dot must stop claiming the feed is live. EventSource reports CONNECTING
    // (already backing off) or CLOSED (it gave up) — either is honest; "open"
    // would be a lie, and a lying status dot on a trading terminal is worse than
    // no dot at all.
    await expect
      .poll(() => dot.getAttribute("data-status"), {
        timeout: 30_000,
        message: "the status dot still reported 'open' with the price feed cut",
      })
      .not.toBe("open");
    await expect(dot).toContainText(/Reconnecting|Disconnected/);

    // The price cell does NOT blank out: GET /api/watchlist carries a price
    // snapshot, so the last known number stays on screen. That is the right
    // behaviour for a terminal — the dot, not the number, is what tells the user
    // the feed has gone stale.
    await expect(priceCell(page, "AAPL")).not.toHaveText("—");

    // --- 3. Recovery, unassisted ---------------------------------------------
    // Note what does NOT happen here: no page.reload(), no button click. The
    // EventSource retry timer reconnects on its own, to the real server.
    await restoreFeed(page);

    await expect(dot).toHaveAttribute("data-status", "open", { timeout: 60_000 });
    await expect(dot).toContainText("Live");

    // And it is genuinely flowing again — a real price arrives, and keeps moving.
    await expect(priceCell(page, "AAPL")).not.toHaveText("—", { timeout: 30_000 });
    const resumed = await readPrice(page, "AAPL");
    await expect
      .poll(() => readPrice(page, "AAPL"), {
        timeout: 30_000,
        message: "prices never moved again after the stream reconnected",
      })
      .not.toBe(resumed);
  });

  test("keeps the terminal usable while the feed is down", async ({ page }) => {
    await openTerminal(page);
    const cash = await readCash(page);

    await killFeed(page);
    await expect
      .poll(() => connectionDot(page).getAttribute("data-status"), { timeout: 30_000 })
      .not.toBe("open");

    // The app does not blank out or crash when the stream is gone. Everything
    // served over plain REST still works: the watchlist, the cash balance, the
    // panels. Only the live prices are missing, and the dot says so.
    await expect(watchlistRows(page)).toHaveCount(10);
    await expect(watchlistRow(page, "AAPL")).toBeVisible();
    expect(await readCash(page)).toBeCloseTo(cash, 2);

    for (const label of ["Watchlist", "Positions", "Trade", "Price chart"]) {
      await expect(page.locator(`section[aria-label="${label}"]`)).toBeVisible();
    }

    // And it comes back on its own.
    await restoreFeed(page);
    await expect(connectionDot(page)).toHaveAttribute("data-status", "open", {
      timeout: 60_000,
    });
  });
});
