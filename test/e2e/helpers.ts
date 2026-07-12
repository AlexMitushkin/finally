/**
 * Shared selectors and actions.
 *
 * Every selector below was taken from the real components in `frontend/src` —
 * nothing here is invented:
 *
 *   data-testid="connection-status"     Header.tsx (also carries data-status)
 *   data-testid="watchlist-row-{TICKER}" WatchlistPanel.tsx
 *   data-testid="price-{TICKER}"        WatchlistPanel.tsx
 *   data-testid="position-row-{TICKER}" PositionsTable.tsx
 *   data-testid="chat-user|chat-assistant" ChatPanel.tsx
 *   data-testid="chat-loading"          ChatPanel.tsx
 *   data-testid="action-chip"           ChatPanel.tsx
 *   section[aria-label="..."]           every panel has a stable aria-label
 *   #add-ticker / #trade-ticker / #trade-qty / #chat-input   labelled inputs
 *
 * Where a value has no test hook (the header stats), we anchor on the visible
 * LABEL text and walk to its sibling, rather than on a Tailwind class — labels
 * are content, classes are styling and will churn.
 */

import { expect, type Locator, type Page } from "@playwright/test";

/** Seeded on a fresh database — backend/app/db/seed.py DEFAULT_TICKERS. */
export const DEFAULT_TICKERS = [
  "AAPL",
  "GOOGL",
  "MSFT",
  "AMZN",
  "TSLA",
  "NVDA",
  "META",
  "JPM",
  "V",
  "NFLX",
] as const;

export const STARTING_CASH = 10_000;

/* -------------------------------------------------------------------------- */
/* Locators                                                                    */
/* -------------------------------------------------------------------------- */

export const connectionDot = (page: Page): Locator =>
  page.getByTestId("connection-status");

export const watchlistPanel = (page: Page): Locator =>
  page.locator('section[aria-label="Watchlist"]');

export const watchlistRows = (page: Page): Locator =>
  watchlistPanel(page).locator("tbody tr");

export const watchlistRow = (page: Page, ticker: string): Locator =>
  page.getByTestId(`watchlist-row-${ticker}`);

export const priceCell = (page: Page, ticker: string): Locator =>
  page.getByTestId(`price-${ticker}`);

export const positionsPanel = (page: Page): Locator =>
  page.locator('section[aria-label="Positions"]');

export const positionRow = (page: Page, ticker: string): Locator =>
  page.getByTestId(`position-row-${ticker}`);

export const tradeBar = (page: Page): Locator =>
  page.locator('section[aria-label="Trade"]');

export const heatmapPanel = (page: Page): Locator =>
  page.locator('section[aria-label="Portfolio heatmap"]');

export const pnlChartPanel = (page: Page): Locator =>
  page.locator('section[aria-label="Portfolio value over time"]');

export const priceChartPanel = (page: Page): Locator =>
  page.locator('section[aria-label="Price chart"]');

export const chatPanel = (page: Page): Locator =>
  page.locator('aside[aria-label="AI assistant"]');

/**
 * A header stat's value.
 *
 * Header.tsx renders each stat as:
 *   <span class="panel-title">Cash</span>
 *   <span class="tnum ...">$9,430.03</span>
 * so the value is the label's next sibling <span>.
 */
export const headerStat = (page: Page, label: string): Locator =>
  page
    .locator("header")
    .getByText(label, { exact: true })
    .locator("xpath=following-sibling::span[1]");

/**
 * The hero figure. Its markup differs from the other stats:
 *   <span class="panel-title">Total value</span>
 *   <div class="flex items-baseline"><span>$10,000.00</span><span>+$0.00 (…)</span></div>
 */
export const totalValue = (page: Page): Locator =>
  page
    .locator("header")
    .getByText("Total value", { exact: true })
    .locator("xpath=following-sibling::div[1]")
    .locator("span")
    .first();

/* -------------------------------------------------------------------------- */
/* Parsing                                                                     */
/* -------------------------------------------------------------------------- */

/** "$9,430.03" -> 9430.03,  "+$32.80" -> 32.80,  "-$12.10" -> -12.10 */
export function parseMoney(text: string): number {
  const cleaned = text.replace(/[$,\s]/g, "").replace(/^\+/, "");
  const value = Number.parseFloat(cleaned);
  if (!Number.isFinite(value)) {
    throw new Error(`Expected a money value, got ${JSON.stringify(text)}`);
  }
  return value;
}

export async function readMoney(locator: Locator): Promise<number> {
  return parseMoney((await locator.innerText()).trim());
}

export const readCash = (page: Page): Promise<number> =>
  readMoney(headerStat(page, "Cash"));

export const readTotalValue = (page: Page): Promise<number> =>
  readMoney(totalValue(page));

/* -------------------------------------------------------------------------- */
/* Actions                                                                     */
/* -------------------------------------------------------------------------- */

/**
 * Load the terminal and wait until it is genuinely live: the SSE stream is open
 * AND a real price has replaced the "—" placeholder. Nearly every assertion in
 * the suite depends on prices existing, so this is the universal entry point.
 */
export async function openTerminal(page: Page, ticker = "AAPL"): Promise<void> {
  await page.goto("/");
  await expect(connectionDot(page)).toHaveAttribute("data-status", "open", {
    timeout: 30_000,
  });
  await expect(priceCell(page, ticker)).not.toHaveText("—", { timeout: 30_000 });
}

/** The live price shown for a ticker in the watchlist (formatPrice -> "193.40"). */
export async function readPrice(page: Page, ticker: string): Promise<number> {
  const text = (await priceCell(page, ticker).innerText()).trim();
  const value = Number.parseFloat(text);
  if (!Number.isFinite(value)) {
    throw new Error(`No live price for ${ticker} yet (cell reads ${JSON.stringify(text)})`);
  }
  return value;
}

/**
 * Submit a market order through the trade bar and wait for the outcome.
 *
 * TradeBar.tsx renders success as <p role="status">Bought 5 AAPL</p> and failure
 * as <p role="alert">…</p>, both inside the Trade section — so we scope to that
 * section (the header and chat panel also contain role="status" nodes).
 */
export async function submitTrade(
  page: Page,
  side: "buy" | "sell",
  ticker: string,
  quantity: number,
): Promise<void> {
  const bar = tradeBar(page);
  await bar.locator("#trade-ticker").fill(ticker);
  await bar.locator("#trade-qty").fill(String(quantity));
  await bar.getByRole("button", { name: side === "buy" ? "Buy" : "Sell", exact: true }).click();

  const verb = side === "buy" ? "Bought" : "Sold";
  const confirmation = bar.locator('[role="status"]');
  const failure = bar.locator('[role="alert"]');

  // Surface the backend's user-facing error verbatim instead of a timeout.
  await expect
    .poll(
      async () => {
        if (await failure.isVisible()) return `FAILED: ${await failure.innerText()}`;
        if (await confirmation.isVisible()) return (await confirmation.innerText()).trim();
        return "";
      },
      { timeout: 20_000, message: `Trade ${side} ${quantity} ${ticker} produced no response` },
    )
    .toContain(`${verb} ${quantity} ${ticker}`);
}

/** Send a chat message and wait for the assistant's reply to land. */
export async function sendChat(page: Page, message: string): Promise<Locator> {
  const chat = chatPanel(page);
  const repliesBefore = await chat.getByTestId("chat-assistant").count();

  await chat.locator("#chat-input").fill(message);
  await chat.getByRole("button", { name: "Send", exact: true }).click();

  const replies = chat.getByTestId("chat-assistant");
  await expect(replies).toHaveCount(repliesBefore + 1, { timeout: 30_000 });
  // Any error the panel surfaced (503 / 404) would appear here instead of a reply.
  await expect(chat.locator('[role="alert"]')).toHaveCount(0);

  return replies.nth(repliesBefore);
}
