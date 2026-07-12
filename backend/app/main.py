"""FastAPI application: lifespan wiring, routers, and static frontend serving."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from app import config
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.portfolio import router as portfolio_router
from app.api.watchlist import router as watchlist_router
from app.db.database import connect, init_db
from app.market import PriceCache, create_market_data_source, create_stream_router
from app.services.opens import open_prices
from app.services.portfolio import record_snapshot
from app.state import set_app_state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# Created at import time so create_stream_router() can bind to it below; the
# lifespan hands this same instance to the market data source.
price_cache = PriceCache()


def _watchlist_tickers() -> list[str]:
    """Tickers the market source should track at startup (the DB watchlist)."""
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT ticker FROM watchlist WHERE user_id = ? ORDER BY added_at ASC, rowid ASC",
            (config.DEFAULT_USER_ID,),
        ).fetchall()
        return [row["ticker"] for row in rows]
    finally:
        conn.close()


def _snapshot_once() -> None:
    """Record one portfolio snapshot on its own connection (runs in a worker thread)."""
    conn = connect()
    try:
        record_snapshot(conn, price_cache)
    finally:
        conn.close()


async def _snapshot_loop(interval: int = config.SNAPSHOT_INTERVAL_SECONDS) -> None:
    """Persist the portfolio's total value every `interval` seconds (PLAN §7)."""
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(_snapshot_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Portfolio snapshot failed")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup: init DB -> start market data -> start the snapshot task."""
    init_db()

    market_source = create_market_data_source(price_cache)
    tickers = _watchlist_tickers()
    await market_source.start(tickers)
    set_app_state(app, price_cache, market_source)

    # Freeze each seeded ticker's session open now that the source has primed the
    # cache, so the watchlist's daily change % is anchored to boot rather than to
    # whenever the first request lands.
    open_prices.observe_cache(price_cache)

    snapshot_task = asyncio.create_task(_snapshot_loop(), name="portfolio-snapshots")
    logger.info("FinAlly backend ready: %d tickers, db=%s", len(tickers), config.DB_PATH)

    try:
        yield
    finally:
        snapshot_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await snapshot_task
        await market_source.stop()
        logger.info("FinAlly backend stopped")


class SPAStaticFiles(StaticFiles):
    """Static files with an SPA fallback: unknown paths serve index.html.

    Deep links like /portfolio must render the app rather than 404. API paths are
    never handled here — their routes are registered before this mount, so anything
    starting with "api" that reaches us is a genuine miss and keeps its 404.

    Two ways a miss surfaces, and we have to handle both: StaticFiles raises 404 when
    there is nothing to serve, but Next.js exports an ``out/404.html``, and with
    ``html=True`` Starlette *serves that file with a 404 status* instead of raising.
    Catching only the exception (the obvious implementation) is therefore dead code
    against a real Next.js export — deep links would return Next's 404 page.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.startswith("api"):
                raise
            response = None

        if response is not None and (response.status_code != 404 or path.startswith("api")):
            return response

        index = await super().get_response("index.html", scope)
        if index.status_code != 200:
            # No index.html to fall back to — surface the original miss.
            if response is not None:
                return response
            raise StarletteHTTPException(status_code=404)
        return index


def create_app() -> FastAPI:
    app = FastAPI(
        title="FinAlly",
        description="AI Trading Workstation",
        version="0.1.0",
        lifespan=lifespan,
    )

    if config.DEV_MODE:
        # Next.js dev server on :3000 talks to this backend cross-origin.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.DEV_CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        logger.info("DEV_MODE: CORS enabled for %s", config.DEV_CORS_ORIGINS)

    app.include_router(health_router)
    app.include_router(portfolio_router)
    app.include_router(watchlist_router)
    app.include_router(create_stream_router(price_cache))
    app.include_router(chat_router)

    # Static mount stays last: it claims "/" and would shadow /api/* otherwise.
    _mount_static(app, config.STATIC_DIR)
    return app


def _mount_static(app: FastAPI, static_dir: Path) -> None:
    """Mount the Next.js export at '/', last, so /api/* always wins.

    The frontend may not be built yet (it is developed in parallel, and in dev the
    Next.js server serves it) — a missing directory must never break startup.
    """
    if not static_dir.is_dir():
        logger.warning("Static dir %s not found — serving API only", static_dir)

        @app.get("/", include_in_schema=False)
        def index_placeholder() -> dict:
            return {
                "status": "ok",
                "message": "FinAlly API is running. The frontend build was not found.",
                "docs": "/docs",
            }

        return

    app.mount("/", SPAStaticFiles(directory=str(static_dir), html=True), name="static")
    logger.info("Serving static frontend from %s", static_dir)


app = create_app()
