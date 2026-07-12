"""Application-wide singletons (price cache + market data source).

The instances live on ``app.state`` and are exposed to routes as FastAPI
dependencies so tests can inject fakes with ``app.dependency_overrides``.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request

from app.market import MarketDataSource, PriceCache


@dataclass(slots=True)
class AppState:
    """Singletons created during lifespan startup."""

    price_cache: PriceCache
    market_source: MarketDataSource


def set_app_state(app, price_cache: PriceCache, market_source: MarketDataSource) -> AppState:
    """Attach the singletons to ``app.state`` and return the bundle."""
    state = AppState(price_cache=price_cache, market_source=market_source)
    app.state.price_cache = price_cache
    app.state.market_source = market_source
    app.state.app_state = state
    return state


def get_price_cache(request: Request) -> PriceCache:
    """FastAPI dependency: the shared PriceCache."""
    cache = getattr(request.app.state, "price_cache", None)
    if cache is None:  # pragma: no cover - only if lifespan did not run
        raise HTTPException(status_code=503, detail="Market data is not available.")
    return cache


def get_market_source(request: Request) -> MarketDataSource:
    """FastAPI dependency: the shared MarketDataSource."""
    source = getattr(request.app.state, "market_source", None)
    if source is None:  # pragma: no cover - only if lifespan did not run
        raise HTTPException(status_code=503, detail="Market data is not available.")
    return source
