import { defineConfig, devices } from "@playwright/test";

/**
 * FinAlly E2E configuration (PLAN §12).
 *
 * Target selection:
 *   - default:            http://localhost:8000  (the app started by scripts/start_*)
 *   - docker-compose.test: PLAYWRIGHT_BASE_URL=http://app:8000
 *   - any other server:   PLAYWRIGHT_BASE_URL=http://host:port npx playwright test
 *
 * The app must be running with LLM_MOCK=true for the chat spec to pass; without
 * a key and without the mock, /api/chat answers 503 by design.
 */
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:8000";

export default defineConfig({
  testDir: "./e2e",

  /*
   * SERIAL, ONE WORKER — not a performance oversight.
   *
   * FinAlly is single-user by design: one SQLite database, one cash balance, one
   * watchlist, one in-process price simulator. Parallel tests would spend each
   * other's cash and remove each other's tickers. The specs are numbered because
   * they run in file order and 01 asserts a pristine $10,000 book.
   */
  fullyParallel: false,
  workers: 1,

  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,

  // Generous: the market simulator ticks every ~500ms and the SSE reconnect
  // test deliberately waits out a real EventSource retry cycle.
  timeout: 60_000,
  expect: { timeout: 15_000 },

  reporter: process.env.CI
    ? [["list"], ["html", { open: "never" }]]
    : [["list"], ["html", { open: "never" }]],

  use: {
    baseURL,
    // Desktop-first (PLAN §2): the terminal layout is dense and assumes a wide
    // viewport. At 1280x720 the panels still render, but this matches the design.
    viewport: { width: 1600, height: 1000 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },

  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
