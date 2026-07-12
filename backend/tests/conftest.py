"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.db.database import connect, get_db, init_db
from app.market import MarketDataSource, PriceCache

# Deterministic prices — tests must never depend on the simulator's randomness.
TEST_PRICES: dict[str, float] = {
    "AAPL": 190.00,
    "GOOGL": 175.00,
    "MSFT": 420.00,
    "AMZN": 185.00,
    "TSLA": 250.00,
    "NVDA": 800.00,
    "META": 500.00,
    "JPM": 195.00,
    "V": 280.00,
    "NFLX": 600.00,
}

# Price the fake data source assigns to a newly added ticker.
NEW_TICKER_PRICE = 100.0


@pytest.fixture
def event_loop_policy():
    """Use the default event loop policy for all async tests."""
    import asyncio

    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture(autouse=True)
def _reset_open_prices() -> Iterator[None]:
    """The session-open registry is a process global — isolate it between tests."""
    from app.services.opens import open_prices

    open_prices.clear()
    yield
    open_prices.clear()


@pytest.fixture
def db_conn() -> Iterator[sqlite3.Connection]:
    """A fresh, schema-initialized, seeded in-memory database."""
    conn = connect(":memory:")
    init_db(conn)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def empty_db() -> Iterator[sqlite3.Connection]:
    """A connection to an empty database — no schema, no seed."""
    conn = connect(":memory:")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def price_cache() -> PriceCache:
    """A PriceCache pre-seeded with deterministic prices for the default tickers."""
    cache = PriceCache()
    for ticker, price in TEST_PRICES.items():
        cache.update(ticker, price)
    return cache


@pytest.fixture
def empty_cache() -> PriceCache:
    """A PriceCache with no ticks yet (simulates startup before the first update)."""
    return PriceCache()


class FakeMarketSource(MarketDataSource):
    """In-memory MarketDataSource that records calls and prices any symbol.

    Mirrors SimulatorDataSource's contract: add_ticker seeds the cache
    synchronously, remove_ticker evicts from the cache.
    """

    def __init__(self, price_cache: PriceCache, tickers: list[str] | None = None) -> None:
        self.cache = price_cache
        self._tickers: list[str] = list(tickers or [])
        self.added: list[str] = []
        self.removed: list[str] = []
        self.started = False
        self.stopped = False

    async def start(self, tickers: list[str]) -> None:
        self._tickers = list(tickers)
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def add_ticker(self, ticker: str) -> None:
        if ticker not in self._tickers:
            self._tickers.append(ticker)
        self.added.append(ticker)
        if self.cache.get(ticker) is None:
            self.cache.update(ticker, NEW_TICKER_PRICE)

    async def remove_ticker(self, ticker: str) -> None:
        self._tickers = [t for t in self._tickers if t != ticker]
        self.removed.append(ticker)
        self.cache.remove(ticker)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)


@pytest.fixture
def market_source(price_cache: PriceCache) -> FakeMarketSource:
    return FakeMarketSource(price_cache, tickers=list(TEST_PRICES))


@pytest.fixture
def client(
    db_conn: sqlite3.Connection,
    price_cache: PriceCache,
    market_source: FakeMarketSource,
) -> Iterator[TestClient]:
    """TestClient against the real app object, wired to the test DB/cache/source.

    Constructed without a `with` block on purpose: that skips the lifespan, so no
    real market simulator starts and no real database file is created.
    """
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db_conn
    app.state.price_cache = price_cache
    app.state.market_source = market_source
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        app.state.price_cache = None
        app.state.market_source = None
