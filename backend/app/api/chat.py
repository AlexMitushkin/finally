"""Chat endpoints (CONTRACTS §5).

POST /api/chat is ``async def``: it awaits the LLM and the async watchlist service,
so blocking DB work is pushed to threads rather than run inline. GET /api/chat/history
is sync ``def`` — FastAPI threadpools it like every other DB read.

The endpoint must never 500 on bad model output. Only a genuine outage (no API key,
provider down, timeout) produces a 503; malformed content and rejected trades come
back as a normal 200 with the failure described in `actions` and in `message`.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from app.db.database import get_db
from app.llm import (
    HISTORY_TURNS,
    LLMClient,
    LLMUnavailableError,
    append_failure_notes,
    build_context,
    build_messages,
    create_llm_client,
    execute_actions,
    load_messages,
    load_turns,
    save_exchange,
)
from app.market import MarketDataSource, PriceCache
from app.state import get_market_source, get_price_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_MESSAGE_LENGTH = 2000
UNAVAILABLE_PREFIX = "AI assistant unavailable"


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("Message must not be empty.")
        return text


def _unavailable(reason: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"{UNAVAILABLE_PREFIX}: {reason}",
    )


def get_llm_client() -> LLMClient:
    """FastAPI dependency: the configured client (mock or live).

    A missing API key is a configuration outage, not a bad request -> 503.
    Tests override this dependency to inject a stub.
    """
    try:
        return create_llm_client()
    except LLMUnavailableError as exc:
        raise _unavailable(str(exc)) from exc


@router.post("")
async def create_chat_message(
    body: ChatRequest,
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
    market_source: MarketDataSource = Depends(get_market_source),
    client: LLMClient = Depends(get_llm_client),
) -> dict:
    """Chat with FinAlly. Any trades or watchlist edits it returns are auto-executed."""
    # 1. Portfolio state + recent conversation (blocking SQLite -> worker thread).
    context = await asyncio.to_thread(build_context, conn, price_cache)
    history = await asyncio.to_thread(load_turns, conn, HISTORY_TURNS)

    # 2-3. Prompt the model and parse its structured reply.
    messages = build_messages(context, history, body.message)
    try:
        response = await client.complete(messages, context)
    except LLMUnavailableError as exc:
        raise _unavailable(str(exc)) from exc
    except Exception as exc:  # defensive: an unexpected client bug is still an outage, not a 500
        logger.exception("Unexpected error from the LLM client")
        raise _unavailable(f"{type(exc).__name__}") from exc

    # 4-5. Auto-execute. Failures are reported, not raised.
    actions = await execute_actions(conn, price_cache, market_source, response)
    message = append_failure_notes(response.message, actions)

    # 6. Persist both turns.
    created_at = await asyncio.to_thread(save_exchange, conn, body.message, message, actions)

    # 7. The full response object.
    return {"message": message, "actions": actions, "created_at": created_at}


@router.get("/history")
def read_chat_history(
    limit: int = Query(50, ge=1, le=500),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Recent conversation, oldest first — the frontend restores the panel from this."""
    return {"messages": load_messages(conn, limit=limit)}
