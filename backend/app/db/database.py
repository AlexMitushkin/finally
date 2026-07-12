"""SQLite connection management and lazy schema initialization.

Design notes:
- stdlib ``sqlite3`` only (no ORM, no aiosqlite).
- One connection per request (``get_db``); connections are cheap for SQLite.
- Route handlers that touch the DB are sync ``def`` so FastAPI runs them in a
  threadpool — blocking SQLite calls never stall the event loop. Hence
  ``check_same_thread=False`` plus WAL + a busy timeout for concurrent readers.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from app import config

SCHEMA_PATH: Path = Path(__file__).resolve().parent / "schema.sql"

# Tables the schema must provide; used to detect a fresh/incomplete database.
REQUIRED_TABLES: frozenset[str] = frozenset(
    {
        "users_profile",
        "watchlist",
        "positions",
        "trades",
        "portfolio_snapshots",
        "chat_messages",
    }
)


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string with a 'Z' suffix."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection, creating the parent directory if needed."""
    path = Path(db_path) if db_path is not None else config.DB_PATH

    # ":memory:" and other URIs have no parent directory to create.
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if str(path) != ":memory:":
        # WAL lets the snapshot background task write while requests read.
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _existing_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def init_db(conn: sqlite3.Connection | None = None) -> None:
    """Create the schema and seed defaults if needed. Safe to run repeatedly.

    Idempotent on two levels: the DDL is all ``IF NOT EXISTS``, and seeding
    skips rows that already exist. Running this against a populated database
    leaves it untouched.
    """
    from app.db.seed import seed_defaults

    owned = conn is None
    conn = conn or connect()
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()

        missing = REQUIRED_TABLES - _existing_tables(conn)
        if missing:  # pragma: no cover - schema.sql covers every required table
            raise RuntimeError(f"Schema initialization incomplete; missing tables: {missing}")

        seed_defaults(conn)
    finally:
        if owned:
            conn.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency yielding a per-request connection."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
