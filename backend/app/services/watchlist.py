"""Watchlist service: CRUD that also keeps the market data source in sync.

Adding a ticker registers it with the live data source so prices start flowing;
removing one unregisters it and drops it from the price cache.
"""

from __future__ import annotations

import re
import sqlite3
import uuid

from app import config
from app.db.database import utc_now_iso
from app.market import MarketDataSource, PriceCache
from app.services.opens import open_prices

# Real symbols are 1-6 characters: letters, optionally with a class suffix (BRK.B).
TICKER_PATTERN = re.compile(r"^[A-Z][A-Z.\-]{0,5}$")


class WatchlistError(Exception):
    """A watchlist operation failed. The message is user-safe.

    ``not_found`` distinguishes a 404 (ticker absent) from a 400 (bad request).
    """

    def __init__(self, message: str, *, not_found: bool = False) -> None:
        super().__init__(message)
        self.not_found = not_found


def _normalize_ticker(ticker: str) -> str:
    return (ticker or "").strip().upper()


def _build_item(ticker: str, added_at: str, price_cache: PriceCache) -> dict:
    """Watchlist item shape (CONTRACTS §5). Price fields are null before the first tick.

    ``open_price`` is the ticker's session open — the frontend's denominator for the
    daily change %. Observing here is a safety net: opens are normally recorded at
    startup (seeded tickers) or on add, but a ticker whose first tick lands later
    still gets one the first time it is read.
    """
    update = price_cache.get(ticker)
    if update is None:
        return {
            "ticker": ticker,
            "price": None,
            "previous_price": None,
            "change": None,
            "change_percent": None,
            "direction": None,
            "open_price": open_prices.get(ticker),
            "added_at": added_at,
        }
    return {
        "ticker": ticker,
        "price": update.price,
        "previous_price": update.previous_price,
        "change": update.change,
        "change_percent": update.change_percent,
        "direction": update.direction,
        "open_price": open_prices.observe(ticker, update.price),
        "added_at": added_at,
    }


def get_watchlist(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    user_id: str = config.DEFAULT_USER_ID,
) -> list[dict]:
    """All watched tickers with their latest prices, in the order they were added."""
    rows = conn.execute(
        "SELECT ticker, added_at, rowid AS rid FROM watchlist "
        "WHERE user_id = ? ORDER BY added_at ASC, rid ASC",
        (user_id,),
    ).fetchall()
    return [_build_item(row["ticker"], row["added_at"], price_cache) for row in rows]


def _exists(conn: sqlite3.Connection, user_id: str, ticker: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT ticker, added_at FROM watchlist WHERE user_id = ? AND ticker = ?",
        (user_id, ticker),
    ).fetchone()


async def add_ticker(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    market_source: MarketDataSource,
    ticker: str,
    user_id: str = config.DEFAULT_USER_ID,
) -> dict:
    """Add a ticker to the watchlist and register it with the data source.

    Raises WatchlistError if the symbol is malformed or already watched.
    Returns the new watchlist item.
    """
    symbol = _normalize_ticker(ticker)
    if not TICKER_PATTERN.match(symbol):
        raise WatchlistError(f"Invalid ticker '{ticker}'. Use 1-6 letters, for example 'AAPL'.")

    if _exists(conn, user_id, symbol) is not None:
        raise WatchlistError(f"{symbol} is already in your watchlist.")

    # Register with the data source first so the response carries a live price
    # (the simulator seeds the cache synchronously on add).
    await market_source.add_ticker(symbol)

    added_at = utc_now_iso()
    try:
        with conn:
            conn.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, ?, ?, ?)",
                (str(uuid.uuid4()), user_id, symbol, added_at),
            )
    except sqlite3.IntegrityError as exc:
        # Lost a race against a concurrent add — undo the source registration.
        await market_source.remove_ticker(symbol)
        raise WatchlistError(f"{symbol} is already in your watchlist.") from exc

    return _build_item(symbol, added_at, price_cache)


async def remove_ticker(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    market_source: MarketDataSource,
    ticker: str,
    user_id: str = config.DEFAULT_USER_ID,
) -> None:
    """Remove a ticker from the watchlist and unregister it from the data source.

    Raises WatchlistError(not_found=True) if the ticker is not watched, and a
    plain WatchlistError if an open position would be left without a price feed.
    """
    symbol = _normalize_ticker(ticker)

    if _exists(conn, user_id, symbol) is None:
        raise WatchlistError(f"{symbol} is not in your watchlist.", not_found=True)

    position = conn.execute(
        "SELECT quantity FROM positions WHERE user_id = ? AND ticker = ?",
        (user_id, symbol),
    ).fetchone()
    if position is not None:
        raise WatchlistError(
            f"Cannot remove {symbol}: you hold an open position. Sell your shares first."
        )

    with conn:
        conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND ticker = ?", (user_id, symbol)
        )

    # Stops the price feed and evicts the ticker from the cache.
    await market_source.remove_ticker(symbol)
