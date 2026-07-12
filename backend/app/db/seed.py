"""Default seed data: one user profile and the 10 default watchlist tickers."""

from __future__ import annotations

import sqlite3
import uuid

from app import config
from app.db.database import utc_now_iso

DEFAULT_TICKERS: list[str] = [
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
]


def seed_user_profile(conn: sqlite3.Connection, user_id: str = config.DEFAULT_USER_ID) -> None:
    """Insert the default user profile with the starting cash balance.

    No-op if the profile already exists — an existing cash balance is never reset.
    """
    conn.execute(
        "INSERT OR IGNORE INTO users_profile (id, cash_balance, created_at) VALUES (?, ?, ?)",
        (user_id, config.STARTING_CASH, utc_now_iso()),
    )
    conn.commit()


def seed_watchlist(conn: sqlite3.Connection, user_id: str = config.DEFAULT_USER_ID) -> None:
    """Seed the 10 default tickers, but only into an empty watchlist.

    Guarding on emptiness (rather than per-ticker INSERT OR IGNORE) means a user
    who deliberately removed AAPL does not get it back on the next restart.
    """
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM watchlist WHERE user_id = ?", (user_id,)
    ).fetchone()
    if row["n"] > 0:
        return

    now = utc_now_iso()
    conn.executemany(
        "INSERT OR IGNORE INTO watchlist (id, user_id, ticker, added_at) VALUES (?, ?, ?, ?)",
        [(str(uuid.uuid4()), user_id, ticker, now) for ticker in DEFAULT_TICKERS],
    )
    conn.commit()


def seed_defaults(conn: sqlite3.Connection, user_id: str = config.DEFAULT_USER_ID) -> None:
    """Seed everything a fresh database needs. Idempotent."""
    seed_user_profile(conn, user_id)
    seed_watchlist(conn, user_id)
