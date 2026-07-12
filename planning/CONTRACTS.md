# FinAlly — Build Contracts

**This is the shared contract between the four engineering agents building FinAlly.**
Read this *and* `PLAN.md` before writing any code. `PLAN.md` is the spec (what/why).
This document is the interface contract (exact shapes, exact file ownership).

If you need to deviate from this contract, **do not silently do it** — note the deviation
prominently in your final report so the orchestrator can reconcile the other agents.

---

## 0. Toolchain Notes (read first — this machine is unusual)

- **`uv` is NOT on PATH in new shells.** Always invoke it as **`python -m uv`**.
  - Sync: `python -m uv sync --extra dev`
  - Test: `python -m uv run --extra dev pytest -q`
  - Lint: `python -m uv run --extra dev ruff check app/ tests/`
- **Docker is NOT installed.** Do not attempt `docker build` / `docker run` / `docker compose`.
  Write the Docker artifacts, verify them by inspection/linting, and note that container
  execution is unverified.
- Node 20 + npm 10 are installed and work normally.
- Platform is **Windows**. Prefer forward slashes in code; use `pathlib.Path` in Python.
  Shell for tooling: PowerShell (a Bash tool is also available for POSIX scripts).
- Python is 3.13; the project targets `>=3.12`.

## 1. Current State

The **market data subsystem is already built, tested (73 passing tests), and must not be
modified**. It lives in `backend/app/market/`. See `backend/CLAUDE.md` and
`planning/MARKET_DATA_SUMMARY.md`.

Everything else in the project does not exist yet.

Existing public API you build on (import from `app.market`):

```python
from app.market import (
    PriceCache,              # thread-safe price store
    PriceUpdate,             # frozen dataclass
    MarketDataSource,        # ABC: start/stop/add_ticker/remove_ticker/get_tickers
    create_market_data_source,   # factory -> Simulator or Massive based on MASSIVE_API_KEY
    create_stream_router,    # -> APIRouter serving GET /api/stream/prices
)
```

- `PriceCache.get(ticker) -> PriceUpdate | None`, `.get_price(ticker) -> float | None`,
  `.get_all() -> dict[str, PriceUpdate]`, `.remove(ticker)`, `.version -> int`
- `PriceUpdate` fields: `ticker, price, previous_price, timestamp` (unix float);
  properties: `change`, `change_percent`, `direction` ("up"|"down"|"flat"); `.to_dict()`
- `MarketDataSource`: `await source.start(tickers)`, `await source.add_ticker(t)`,
  `await source.remove_ticker(t)`, `await source.stop()`, `source.get_tickers()`

---

## 2. File Ownership (do not write outside your lane)

| Agent | Owns (exclusive write access) |
|---|---|
| **Backend Engineer** | `backend/app/config.py`, `backend/app/state.py`, `backend/app/db/**`, `backend/app/services/**`, `backend/app/api/__init__.py`, `backend/app/api/portfolio.py`, `backend/app/api/watchlist.py`, `backend/app/api/health.py`, `backend/app/main.py`, `backend/tests/**` (except `tests/llm/`), `backend/pyproject.toml` |
| **LLM Engineer** | `backend/app/llm/**`, `backend/app/api/chat.py`, `backend/tests/llm/**`. May make **one** edit to `backend/app/main.py` (register the chat router) and **one** to `backend/pyproject.toml` (add `litellm`, `python-dotenv`). |
| **Frontend Engineer** | `frontend/**` |
| **DevOps Engineer** | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `scripts/**`, `test/**`, `.env.example` |

Nobody edits `backend/app/market/**`, `planning/**`, `README.md`, or `CLAUDE.md`.

---

## 3. Backend Module Layout

```
backend/app/
├── main.py           # FastAPI app, lifespan, router registration, static mount
├── config.py         # env-driven settings (DB_PATH, STATIC_DIR, DEV_MODE, LLM_MOCK, ...)
├── state.py          # AppState: price_cache + market_source singletons
├── db/
│   ├── schema.sql    # DDL exactly as PLAN.md §7
│   ├── database.py   # connect(), init_db(), get_db() FastAPI dependency
│   └── seed.py       # default user profile + 10 default watchlist tickers
├── services/
│   ├── portfolio.py  # trade execution, valuation, snapshots
│   └── watchlist.py  # watchlist CRUD (also syncs the market data source)
├── api/
│   ├── portfolio.py  # /api/portfolio*
│   ├── watchlist.py  # /api/watchlist*
│   ├── health.py     # /api/health
│   └── chat.py       # /api/chat*        (LLM Engineer)
├── llm/              #                    (LLM Engineer)
└── market/           # DONE — do not modify
```

### Database rules

- Use **stdlib `sqlite3`** (no ORM, no aiosqlite). Connection with
  `check_same_thread=False`, `row_factory = sqlite3.Row`, and `PRAGMA foreign_keys=ON`.
- **DB-touching route handlers are sync `def`** (not `async def`) so FastAPI runs them in a
  threadpool and blocking SQLite never stalls the event loop. Only the SSE endpoint is async.
- **Lazy init**: `init_db()` runs at startup; creates schema + seeds if tables are missing.
  Must be idempotent — safe to run against an existing populated DB.
- All tables carry `user_id TEXT NOT NULL DEFAULT 'default'`. `DEFAULT_USER_ID = "default"`.
- Money: store `REAL`. Round *for display only*, never in stored values, except
  trade `price`, which is rounded to 2dp at execution time.

### `config.py` (exact names — other agents depend on these)

```python
DB_PATH: Path        # env DB_PATH, default <repo_root>/db/finally.db
STATIC_DIR: Path     # env STATIC_DIR, default <repo_root>/frontend/out
DEV_MODE: bool       # env DEV_MODE=true -> enable CORS for http://localhost:3000
LLM_MOCK: bool       # env LLM_MOCK=true
OPENROUTER_API_KEY: str | None
MASSIVE_API_KEY: str | None       # (read by the market factory already)
SNAPSHOT_INTERVAL_SECONDS: int = 30
DEFAULT_USER_ID: str = "default"
STARTING_CASH: float = 10000.0
```

`config.py` must call `load_dotenv()` (python-dotenv) pointing at the **repo root `.env`**
before reading env vars, and must not fail if `.env` is absent.

### `main.py` responsibilities

1. `lifespan`: `init_db()` → build `PriceCache` → `create_market_data_source(cache)` →
   `await source.start(watchlist_tickers_from_db)` → start the 30s snapshot background task.
   On shutdown: cancel task, `await source.stop()`.
2. Store `price_cache` and `market_source` on `app.state` (via `state.py`).
3. Register routers: health, portfolio, watchlist, `create_stream_router(cache)`, chat.
4. Mount the static export **last** (so `/api/*` wins) at `/`, only if `STATIC_DIR` exists;
   serve `index.html` for unknown non-API paths (SPA fallback). Missing dir must not crash.
5. CORS for `http://localhost:3000` only when `DEV_MODE`.

---

## 4. Internal Python Service Interfaces

These signatures are **binding** — the LLM Engineer calls them directly.

```python
# app/services/portfolio.py
class TradeError(Exception): ...   # validation failure; message is user-safe

def get_portfolio(conn, price_cache, user_id=DEFAULT_USER_ID) -> dict
    # -> the GET /api/portfolio body (see §5)

def execute_trade(conn, price_cache, ticker: str, side: str, quantity: float,
                  user_id=DEFAULT_USER_ID) -> dict
    # side in {"buy","sell"}; market order, instant fill at price_cache price.
    # Validates: ticker known to price cache, quantity > 0, sufficient cash (buy),
    # sufficient shares (sell). Raises TradeError on any violation.
    # Commits, records a portfolio snapshot, and returns:
    #   {"id","ticker","side","quantity","price","executed_at"}

def get_history(conn, user_id=DEFAULT_USER_ID, limit: int = 500) -> list[dict]
    # -> [{"total_value": float, "recorded_at": iso8601}], oldest first

def record_snapshot(conn, price_cache, user_id=DEFAULT_USER_ID) -> None
```

```python
# app/services/watchlist.py
class WatchlistError(Exception): ...

def get_watchlist(conn, price_cache, user_id=DEFAULT_USER_ID) -> list[dict]

async def add_ticker(conn, price_cache, market_source, ticker: str,
                     user_id=DEFAULT_USER_ID) -> dict
    # Uppercases ticker. Raises WatchlistError if already present or ticker unknown to
    # the data source. Inserts row AND calls `await market_source.add_ticker(t)`.

async def remove_ticker(conn, price_cache, market_source, ticker: str,
                        user_id=DEFAULT_USER_ID) -> None
    # Raises WatchlistError if not present. Deletes row AND calls
    # `await market_source.remove_ticker(t)`. Must NOT remove a ticker that has an open
    # position — raise WatchlistError in that case.
```

Note `add_ticker`/`remove_ticker` are **async** (they await the market source). Their route
handlers are therefore `async def` and must call blocking DB work directly (fine — these are
single small statements).

Trade validation error messages (user-facing, LLM relays them verbatim):
- `"Unknown ticker 'XYZ' — no price available."`
- `"Quantity must be greater than zero."`
- `"Insufficient cash: need $1,234.56, have $500.00."`
- `"Insufficient shares: tried to sell 10 AAPL, hold 3."`

---

## 5. HTTP API Contract (frontend codes against this)

Base: same origin, `/api`. All responses JSON. Errors: `{"detail": "message"}` with 400
(validation) / 404 (not found) / 500.

### `GET /api/health`
```json
{ "status": "ok", "market_source": "simulator", "tickers": 10 }
```

### `GET /api/portfolio`
```json
{
  "cash_balance": 8234.50,
  "positions": [
    {
      "ticker": "AAPL",
      "quantity": 10,
      "avg_cost": 190.12,
      "current_price": 193.40,
      "market_value": 1934.00,
      "unrealized_pnl": 32.80,
      "unrealized_pnl_percent": 1.725
    }
  ],
  "positions_value": 1934.00,
  "total_value": 10168.50,
  "total_unrealized_pnl": 32.80,
  "total_unrealized_pnl_percent": 1.725,
  "starting_cash": 10000.0
}
```
`current_price` is `null` if the price cache has no tick yet; in that case
`market_value`/`unrealized_pnl` fall back to cost basis (never `null`).
`total_unrealized_pnl_percent` is P&L over **cost basis** of open positions (0.0 if none).

### `POST /api/portfolio/trade`
Request: `{ "ticker": "AAPL", "side": "buy", "quantity": 10 }` (quantity may be fractional)
Response `200`:
```json
{
  "trade": { "id": "uuid", "ticker": "AAPL", "side": "buy", "quantity": 10,
             "price": 193.40, "executed_at": "2026-07-12T10:00:00Z" },
  "portfolio": { "...": "full GET /api/portfolio body, post-trade" }
}
```
Validation failure → `400 {"detail": "Insufficient cash: need $1,934.00, have $500.00."}`

### `GET /api/portfolio/history?limit=500`
```json
{ "snapshots": [ { "total_value": 10000.0, "recorded_at": "2026-07-12T10:00:00Z" } ] }
```

### `GET /api/watchlist`
```json
{
  "watchlist": [
    { "ticker": "AAPL", "price": 193.40, "previous_price": 193.10, "change": 0.30,
      "change_percent": 0.155, "direction": "up", "open_price": 190.00,
      "added_at": "2026-07-12T10:00:00Z" }
  ]
}
```
Price fields are `null` before the first tick.

**`open_price`** (amendment, Phase 3) is the ticker's session-open price — the first price the
market source produced for it in this process. It is the denominator for the **daily change %**
that PLAN §10 asks the watchlist to show: `(live_price - open_price) / open_price * 100`, which
the frontend computes against the live SSE price so it updates on every tick. `null` if the
ticker has no price yet. Note the SSE payload's own `change_percent` is *tick-over-tick* (500ms
noise) and must NOT be used as a daily change.

### `POST /api/watchlist`
Request `{ "ticker": "PYPL" }` → `201` with the single watchlist item (same shape as above).
Duplicate / unknown ticker → `400 {"detail": "..."}`.

### `DELETE /api/watchlist/{ticker}`
→ `204` no content. Not in watchlist → `404`. Has an open position → `400`.

### `GET /api/stream/prices` (already built)
SSE. Each event's `data` is a JSON **object keyed by ticker**:
```
retry: 1000

data: {"AAPL":{"ticker":"AAPL","price":193.4,"previous_price":193.1,"timestamp":1752316800.5,"change":0.3,"change_percent":0.155,"direction":"up"}, "...": {}}
```
Emitted only when the cache version changes (~every 500ms).

### `POST /api/chat` (LLM Engineer)
Request: `{ "message": "buy me 5 shares of nvidia" }`
Response `200`:
```json
{
  "message": "Bought 5 NVDA at $131.20. Your tech concentration is now 62% — consider diversifying.",
  "actions": {
    "trades": [
      { "ticker": "NVDA", "side": "buy", "quantity": 5, "status": "executed",
        "price": 131.20, "error": null }
    ],
    "watchlist_changes": [
      { "ticker": "PYPL", "action": "add", "status": "executed", "error": null }
    ]
  },
  "created_at": "2026-07-12T10:00:00Z"
}
```
- `status` is `"executed"` or `"failed"`; on failure `error` holds the user-safe message
  and `price` is `null`.
- A failed trade is **not** an HTTP error — it comes back 200 with `status: "failed"`, and
  the assistant's `message` explains it.
- LLM/provider outage → `503 {"detail": "AI assistant unavailable: <reason>"}`.

### `GET /api/chat/history?limit=50` (LLM Engineer)
```json
{ "messages": [ { "id": "uuid", "role": "user", "content": "hi", "actions": null,
                  "created_at": "2026-07-12T10:00:00Z" } ] }
```
Oldest first. `actions` on assistant rows is the same object as `POST /api/chat`'s `actions`.
The frontend calls this on mount to restore the conversation.

---

## 6. Frontend Contract

- **Next.js 15 + TypeScript + App Router**, `output: 'export'` in `next.config.ts`
  (build output → `frontend/out`, which the backend serves and the Dockerfile copies).
- `images: { unoptimized: true }` (required for static export).
- **Tailwind CSS v4** with the PLAN's dark theme. Colors: accent yellow `#ecad0a`,
  blue primary `#209dd7`, purple secondary `#753991` (submit buttons), bg `#0d1117`.
- **API base**: `const API = process.env.NEXT_PUBLIC_API_URL ?? ''`. Empty string = same
  origin (production). For local dev against the backend set
  `NEXT_PUBLIC_API_URL=http://localhost:8000` in `frontend/.env.local` and run the backend
  with `DEV_MODE=true` (it then sends CORS headers for `localhost:3000`).
  **Do not use `next.config` rewrites** — they are incompatible with `output: 'export'`.
- **SSE**: native `EventSource` against `${API}/api/stream/prices`. Parse `event.data` as the
  ticker-keyed object above. Track connection state (`connecting`/`open`/`error`) for the
  header status dot. EventSource auto-reconnects; surface the state, don't reimplement retry.
- **Sparklines** accumulate client-side from the SSE stream since page load (cap ~120 points
  per ticker, drop oldest).
- Charts: **Recharts**. Invoke the `dataviz` skill before writing chart code.
- Unit tests: **Vitest + React Testing Library + jsdom** (`npm test`).
- Must build clean: `npm run build` produces `frontend/out/index.html`.

---

## 7. Conventions

- Timestamps crossing the API are **ISO-8601 UTC strings with a `Z` suffix**
  (`datetime.now(timezone.utc).isoformat().replace("+00:00","Z")`). The only exception is
  the SSE `timestamp`, which is a unix float (already shipped).
- Tickers are **uppercase** everywhere; normalize on input at every boundary.
- IDs are `str(uuid.uuid4())`.
- Python: ruff-clean (`line-length = 100`), full type hints, `from __future__ import annotations`.
- Every agent writes unit tests for their own code and leaves the whole suite green:
  `python -m uv run --extra dev pytest -q` (backend) / `npm test` (frontend).
- Do not commit to git. The orchestrator handles commits.
</content>
