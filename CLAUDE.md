# FinAlly Project - the Finance Ally

All project documentation is in the `planning` directory.

The key document is PLAN.md, included in full below. Consult the planning docs only when required.

## Status: the platform is built

All four components are complete and green: the market data subsystem, the FastAPI backend
(database, portfolio/trade services, watchlist, SSE), the AI chat integration, the Next.js
frontend, and the Docker/scripts/E2E infrastructure.

- `planning/CONTRACTS.md` — **the interface contract**: file ownership, the exact HTTP API
  shapes, and the internal service signatures. Read this before changing anything that crosses
  a module boundary; the frontend, backend and LLM layers are all coded against it.
- `planning/MARKET_DATA_SUMMARY.md` — the market data subsystem (details in `planning/archive`).
- `backend/CLAUDE.md` — backend developer guide.

## Toolchain notes for this machine

- **`uv` is not on PATH** — invoke it as `python -m uv` (e.g. `python -m uv run --extra dev pytest -q`).
- **Docker is not installed.** The Dockerfile, compose files and start/stop scripts are written
  but have never been built or run. Everything else is verified without them.

## Running it

```bash
# backend (serves the built frontend at / and the API at /api/*)
cd backend
python -m uv run uvicorn app.main:app --port 8000
# set LLM_MOCK=true to use the deterministic offline assistant (no API key needed)

# frontend, rebuilt after a change
cd frontend && npm run build      # -> frontend/out, served by the backend

# tests
cd backend  && python -m uv run --extra dev pytest -q   # 388
cd frontend && npm test                                 # 116
cd test     && npx playwright test                      # 20 E2E (needs the app running)
```

An `OPENROUTER_API_KEY` in a repo-root `.env` enables the real LLM; without one, use `LLM_MOCK=true`.

@planning/PLAN.md
