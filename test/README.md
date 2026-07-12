# FinAlly — E2E tests

Playwright tests covering PLAN §12: fresh start, watchlist CRUD, buy/sell,
portfolio visualizations, AI chat (mocked), and SSE reconnection.

## Run against Docker (self-contained)

Brings up the app container + a Playwright container. Browser dependencies stay
out of the production image.

```bash
cd test
docker compose -f docker-compose.test.yml up --build --force-recreate \
    --abort-on-container-exit --exit-code-from playwright

docker compose -f docker-compose.test.yml down -v   # clean up
```

`--force-recreate` is not optional: `01-fresh-start.spec.ts` asserts a pristine
$10,000 book and the default 10 tickers, and a recycled container would still be
holding the previous run's trades.

## Run against an app you already have running

```bash
# terminal 1 — the app, with the mock assistant enabled
LLM_MOCK=true ./scripts/start_mac.sh      # or start_windows.ps1

# terminal 2
cd test
npm install
npx playwright install --with-deps chromium   # first time only
npx playwright test                            # defaults to http://localhost:8000
```

Point it anywhere with `PLAYWRIGHT_BASE_URL`:

```bash
PLAYWRIGHT_BASE_URL=http://localhost:8000 npx playwright test
npx playwright test --headed                   # watch it drive the terminal
npx playwright test 03-trading                 # one spec
npx playwright show-report
```

## Requirements the suite makes of the server

| Requirement | Why |
|---|---|
| `LLM_MOCK=true` | `05-chat.spec.ts` needs the deterministic assistant. Without a key and without the mock, `/api/chat` answers `503` by design and the chat specs will fail (correctly). |
| A **fresh database** | Only `01-fresh-start.spec.ts` needs one — it asserts absolute figures ($10,000, 10 tickers). Every other spec asserts *relative* change and restores the book it started with, so they are safe against a book you have already traded. |

## Notes on how these tests are written

- **They run serially, one worker.** FinAlly is single-user: one SQLite file, one
  cash balance, one simulator. Parallel tests would spend each other's cash. The
  spec files are numbered because they execute in file order.
- **Selectors come from the real components.** `data-testid`s
  (`watchlist-row-{TICKER}`, `price-{TICKER}`, `position-row-{TICKER}`,
  `connection-status`, `chat-user` / `chat-assistant`, `action-chip`) and the
  stable `aria-label` on every panel. Header stats have no test hook, so they are
  located by their visible label text — content, not Tailwind classes.
- **Money assertions are relative, with tolerance.** The simulator moves prices
  between reading one and filling an order, so "cash fell by roughly quantity ×
  price" is the honest assertion; an exact post-trade balance would be flaky by
  construction.
- **The SSE test cuts the browser's network, not the server.** That is precisely
  the promise the frontend makes: `EventSource` retries by itself and the header
  dot reports the real `readyState`.
