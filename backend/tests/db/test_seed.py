"""Tests for default seed data."""

from __future__ import annotations

import sqlite3

from app import config
from app.db.database import init_db
from app.db.seed import DEFAULT_TICKERS, seed_defaults, seed_user_profile, seed_watchlist


def _tickers(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT ticker FROM watchlist WHERE user_id = 'default' ORDER BY added_at, rowid"
    ).fetchall()
    return [row["ticker"] for row in rows]


class TestSeedUserProfile:
    def test_creates_default_profile_with_starting_cash(self, db_conn: sqlite3.Connection) -> None:
        row = db_conn.execute("SELECT * FROM users_profile WHERE id = 'default'").fetchone()
        assert row["cash_balance"] == config.STARTING_CASH == 10000.0
        assert row["created_at"].endswith("Z")

    def test_exactly_one_profile(self, db_conn: sqlite3.Connection) -> None:
        assert db_conn.execute("SELECT COUNT(*) AS n FROM users_profile").fetchone()["n"] == 1

    def test_does_not_reset_existing_cash_balance(self, db_conn: sqlite3.Connection) -> None:
        db_conn.execute("UPDATE users_profile SET cash_balance = 55.0 WHERE id = 'default'")
        db_conn.commit()

        seed_user_profile(db_conn)

        cash = db_conn.execute("SELECT cash_balance FROM users_profile").fetchone()["cash_balance"]
        assert cash == 55.0


class TestSeedWatchlist:
    def test_seeds_the_ten_default_tickers_in_order(self, db_conn: sqlite3.Connection) -> None:
        assert _tickers(db_conn) == DEFAULT_TICKERS
        assert DEFAULT_TICKERS == [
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

    def test_reseeding_does_not_duplicate(self, db_conn: sqlite3.Connection) -> None:
        seed_watchlist(db_conn)
        seed_defaults(db_conn)
        assert len(_tickers(db_conn)) == 10

    def test_does_not_restore_a_deliberately_removed_ticker(
        self, db_conn: sqlite3.Connection
    ) -> None:
        """A non-empty watchlist is left alone — removals survive restarts."""
        db_conn.execute("DELETE FROM watchlist WHERE ticker = 'AAPL'")
        db_conn.commit()

        init_db(db_conn)  # simulates an app restart

        assert "AAPL" not in _tickers(db_conn)
        assert len(_tickers(db_conn)) == 9

    def test_reseeds_an_emptied_watchlist(self, db_conn: sqlite3.Connection) -> None:
        db_conn.execute("DELETE FROM watchlist")
        db_conn.commit()

        seed_watchlist(db_conn)

        assert _tickers(db_conn) == DEFAULT_TICKERS
