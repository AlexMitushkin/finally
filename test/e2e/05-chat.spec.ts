/**
 * AI chat with the mock LLM (PLAN §12): send a message, get a response, and see
 * a trade the assistant executed appear inline.
 *
 * REQUIRES LLM_MOCK=true on the server. Without a key and without the mock,
 * POST /api/chat answers 503 by design and the panel shows "temporarily
 * unavailable" — so these assertions would fail for the right reason.
 * docker-compose.test.yml sets it.
 *
 * The assertions are written against the REAL mock in backend/app/llm/mock.py,
 * which parses intents deterministically:
 *   "how is my portfolio doing?" -> a portfolio summary, no actions
 *   "buy 2 shares of NVDA"       -> a real TradeAction, auto-executed
 *   "add PYPL to my watchlist"   -> a real WatchlistChange, auto-executed
 * Actions are only PROPOSALS: they run through the same validators as a manual
 * trade, so an unaffordable one comes back as a failed chip, not a 500.
 */

import { expect, test } from "@playwright/test";
import {
  chatPanel,
  openTerminal,
  positionRow,
  readCash,
  sendChat,
  submitTrade,
  watchlistRow,
} from "./helpers";

test.describe("AI chat (mock LLM)", () => {
  test("answers a portfolio question", async ({ page }) => {
    await openTerminal(page);

    const chat = chatPanel(page);
    const reply = await sendChat(page, "How is my portfolio doing?");

    // The user's message is echoed into the transcript. `.last()` because the
    // panel restores prior conversations from /api/chat/history on mount.
    await expect(chat.getByTestId("chat-user").last()).toContainText(
      "How is my portfolio doing?",
    );

    // ...and the assistant answers with a real, data-driven summary — the mock
    // reads the live portfolio context, so the reply quotes the actual book.
    await expect(reply).not.toBeEmpty();
    await expect(reply).toContainText("$");
    await expect(reply).toContainText(/portfolio|cash|position|total value/i);

    // A question is not an action: THIS reply carries no chips. (Scoped to the
    // reply, not the panel — chips render inside their own message bubble, and
    // older messages restored from history may legitimately carry their own.)
    await expect(reply.getByTestId("action-chip")).toHaveCount(0);

    // The thinking indicator is gone once the reply lands.
    await expect(chat.getByTestId("chat-loading")).toHaveCount(0);
  });

  test("executes a trade it was asked for, and shows it inline", async ({ page }) => {
    await openTerminal(page, "NVDA");

    const cashBefore = await readCash(page);

    const reply = await sendChat(page, "Buy 2 shares of NVDA");

    // --- The action is confirmed inline as a chip ---------------------------
    // ActionChips render INSIDE the assistant's own bubble, so scoping to this
    // reply keeps the assertion honest even with a long restored transcript.
    const chip = reply.getByTestId("action-chip");
    await expect(chip).toHaveCount(1);
    await expect(chip).toContainText("NVDA");
    await expect(chip).toContainText("2");
    // "✓" marks an executed action; a rejected one renders "✕".
    await expect(chip).toContainText("✓");

    await expect(reply).toContainText("NVDA");

    // --- And it really traded: the terminal reflects it ---------------------
    // ChatPanel refreshes the authoritative state whenever the assistant acts.
    const row = positionRow(page, "NVDA");
    await expect(row).toBeVisible();
    await expect(row).toContainText("2");

    await expect
      .poll(() => readCash(page), {
        timeout: 15_000,
        message: "cash did not fall after the assistant bought NVDA",
      })
      .toBeLessThan(cashBefore);

    // --- Restore the book ---------------------------------------------------
    await submitTrade(page, "sell", "NVDA", 2);
    await expect(positionRow(page, "NVDA")).toHaveCount(0);
  });

  test("manages the watchlist on request", async ({ page }) => {
    await openTerminal(page);

    const reply = await sendChat(page, "Add PYPL to my watchlist");

    const chip = reply.getByTestId("action-chip");
    await expect(chip).toHaveCount(1);
    await expect(chip).toContainText("PYPL");
    await expect(chip).toContainText("✓");

    // The watchlist panel picks it up after the panel refreshes state.
    await expect(watchlistRow(page, "PYPL")).toBeVisible({ timeout: 15_000 });

    // --- Restore ------------------------------------------------------------
    await watchlistRow(page, "PYPL").hover();
    await page.getByRole("button", { name: "Remove PYPL" }).click();
    await expect(watchlistRow(page, "PYPL")).toHaveCount(0);
  });

  test("reports a trade it could not afford instead of failing", async ({ page }) => {
    await openTerminal(page);

    const cashBefore = await readCash(page);

    // The mock proposes it; the validator rejects it. A failed action is a 200
    // with status "failed" — never an HTTP error (CONTRACTS §5).
    const reply = await sendChat(page, "Buy 100000 shares of AAPL");

    const chip = reply.getByTestId("action-chip");
    await expect(chip).toHaveCount(1);
    await expect(chip).toContainText("✕");
    await expect(chip).toContainText("failed");

    // Nothing was bought and the cash is untouched.
    await expect(positionRow(page, "AAPL")).toHaveCount(0);
    expect(await readCash(page)).toBeCloseTo(cashBefore, 2);
  });

  test("restores the conversation from history on reload", async ({ page }) => {
    await openTerminal(page);

    await sendChat(page, "How is my portfolio doing?");

    // GET /api/chat/history is called on mount — the transcript must come back.
    await page.reload();

    const chat = chatPanel(page);
    await expect(chat.getByTestId("chat-user").last()).toContainText(
      "How is my portfolio doing?",
      { timeout: 20_000 },
    );
    await expect(chat.getByTestId("chat-assistant").last()).not.toBeEmpty();
  });
});
