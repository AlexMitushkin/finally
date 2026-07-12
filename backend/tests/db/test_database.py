"""Tests for connection handling and schema initialization."""

from __future__ import annotations

import re
import sqlite3

import pytest

from app.db.database import REQUIRED_TABLES, connect, get_db, init_db, utc_now_iso


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


class TestConnect:
    def test_row_factory_returns_mappings(self, db_conn: sqlite3.Connection) -> None:
        row = db_conn.execute("SELECT 1 AS answer").fetchone()
        assert row["answer"] == 1

    def test_foreign_keys_pragma_enabled(self, db_conn: sqlite3.Connection) -> None:
        assert db_conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    def test_creates_parent_directory(self, tmp_path) -> None:
        db_path = tmp_path / "nested" / "deeper" / "finally.db"
        conn = connect(db_path)
        try:
            init_db(conn)
            assert db_path.exists()
        finally:
            conn.close()

    def test_usable_from_another_thread(self, db_conn: sqlite3.Connection) -> None:
        """check_same_thread=False is required: sync routes run in a threadpool."""
        import threading

        result: list[int] = []

        def query() -> None:
            result.append(db_conn.execute("SELECT COUNT(*) AS n FROM watchlist").fetchone()["n"])

        thread = threading.Thread(target=query)
        thread.start()
        thread.join()
        assert result == [10]


class TestInitDb:
    def test_creates_all_required_tables(self, empty_db: sqlite3.Connection) -> None:
        assert not REQUIRED_TABLES & _tables(empty_db)
        init_db(empty_db)
        assert REQUIRED_TABLES <= _tables(empty_db)

    def test_is_idempotent(self, empty_db: sqlite3.Connection) -> None:
        init_db(empty_db)
        init_db(empty_db)
        init_db(empty_db)
        assert REQUIRED_TABLES <= _tables(empty_db)
        counts = empty_db.execute("SELECT COUNT(*) AS n FROM watchlist").fetchone()["n"]
        assert counts == 10

    def test_does_not_disturb_populated_db(self, db_conn: sqlite3.Connection) -> None:
        """Re-init must not wipe user data or reset cash."""
        db_conn.execute("UPDATE users_profile SET cash_balance = 4242.0 WHERE id = 'default'")
        db_conn.execute(
            "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
            "VALUES ('p1', 'default', 'AAPL', 5, 100.0, '2026-01-01T00:00:00Z')"
        )
        db_conn.commit()

        init_db(db_conn)

        cash = db_conn.execute("SELECT cash_balance FROM users_profile").fetchone()["cash_balance"]
        positions = db_conn.execute("SELECT COUNT(*) AS n FROM positions").fetchone()["n"]
        assert cash == 4242.0
        assert positions == 1

    def test_opens_its_own_connection_when_none_given(self, tmp_path, monkeypatch) -> None:
        from app import config

        db_path = tmp_path / "standalone.db"
        monkeypatch.setattr(config, "DB_PATH", db_path)

        init_db()

        assert db_path.exists()
        conn = connect(db_path)
        try:
            assert REQUIRED_TABLES <= _tables(conn)
        finally:
            conn.close()

    def test_side_check_constraint_rejects_bad_side(self, db_conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            db_conn.execute(
                "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
                "VALUES ('t1', 'default', 'AAPL', 'hold', 1, 100.0, '2026-01-01T00:00:00Z')"
            )

    def test_watchlist_ticker_is_unique_per_user(self, db_conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            db_conn.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) "
                "VALUES ('w-dup', 'default', 'AAPL', '2026-01-01T00:00:00Z')"
            )


class TestGetDb:
    def test_yields_and_closes_connection(self, tmp_path, monkeypatch) -> None:
        from app import config

        monkeypatch.setattr(config, "DB_PATH", tmp_path / "dep.db")

        gen = get_db()
        conn = next(gen)
        conn.execute("SELECT 1")

        with pytest.raises(StopIteration):
            next(gen)

        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")  # closed by the generator's finally block


class TestUtcNowIso:
    def test_iso8601_utc_with_z_suffix(self) -> None:
        stamp = utc_now_iso()
        assert stamp.endswith("Z")
        assert "+00:00" not in stamp
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", stamp)
