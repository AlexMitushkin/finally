"""Persistence for the `chat_messages` table.

All functions here are blocking (stdlib sqlite3) — the async chat route calls them
through ``asyncio.to_thread``; the sync history route relies on FastAPI's threadpool.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid

from app import config
from app.db.database import utc_now_iso

logger = logging.getLogger(__name__)


def _parse_actions(raw: str | None) -> dict | None:
    """Decode the stored actions JSON. A corrupt row degrades to null, never a 500."""
    if not raw:
        return None
    try:
        actions = json.loads(raw)
    except ValueError:
        logger.warning("Discarding corrupt actions JSON in chat_messages")
        return None
    return actions if isinstance(actions, dict) else None


def load_messages(
    conn: sqlite3.Connection,
    limit: int = 50,
    user_id: str = config.DEFAULT_USER_ID,
) -> list[dict]:
    """The most recent `limit` messages, returned oldest first (GET /api/chat/history).

    `created_at` is not unique — two rows in one exchange can share a timestamp —
    so rowid breaks ties and keeps user-before-assistant ordering stable.
    """
    limit = max(1, int(limit))
    rows = conn.execute(
        """
        SELECT id, role, content, actions, created_at FROM (
            SELECT id, role, content, actions, created_at, rowid AS rid
            FROM chat_messages
            WHERE user_id = ?
            ORDER BY created_at DESC, rid DESC
            LIMIT ?
        )
        ORDER BY created_at ASC, rid ASC
        """,
        (user_id, limit),
    ).fetchall()

    return [
        {
            "id": row["id"],
            "role": row["role"],
            "content": row["content"],
            "actions": _parse_actions(row["actions"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def load_turns(
    conn: sqlite3.Connection,
    limit: int = 20,
    user_id: str = config.DEFAULT_USER_ID,
) -> list[dict[str, str]]:
    """Recent conversation as bare {role, content} turns for the prompt."""
    return [
        {"role": message["role"], "content": message["content"]}
        for message in load_messages(conn, limit=limit, user_id=user_id)
    ]


def save_exchange(
    conn: sqlite3.Connection,
    user_message: str,
    assistant_message: str,
    actions: dict,
    user_id: str = config.DEFAULT_USER_ID,
) -> str:
    """Persist the user turn and the assistant turn (with its actions). Returns created_at."""
    user_at = utc_now_iso()
    assistant_at = utc_now_iso()

    with conn:  # one transaction: never store half an exchange
        conn.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, ?, 'user', ?, NULL, ?)",
            (str(uuid.uuid4()), user_id, user_message, user_at),
        )
        conn.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, ?, 'assistant', ?, ?, ?)",
            (str(uuid.uuid4()), user_id, assistant_message, json.dumps(actions), assistant_at),
        )

    return assistant_at
