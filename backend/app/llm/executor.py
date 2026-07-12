"""Auto-execution of the actions the assistant returned (PLAN §9).

Every action goes through the *same* service functions a manual click would hit —
there is no separate "LLM trade" path, so validation cannot drift between them.

A failed action is a normal outcome, not an error: it comes back as
``status: "failed"`` with a user-safe message, the chat request still returns 200,
and the assistant explains what went wrong.

Threading: ``execute_trade`` is sync and does several statements plus a snapshot,
so it runs in a worker thread (the connection is ``check_same_thread=False``, and
actions run strictly one at a time). ``add_ticker``/``remove_ticker`` are already
async — they are awaited directly.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3

from app import config
from app.llm.schema import LLMResponse, TradeAction, WatchlistChange
from app.market import MarketDataSource, PriceCache
from app.services.portfolio import TradeError, execute_trade
from app.services.watchlist import WatchlistError, add_ticker, remove_ticker

logger = logging.getLogger(__name__)

EXECUTED = "executed"
FAILED = "failed"

# Tolerate the model's near-misses on the action verb rather than failing the user.
ADD_VERBS = frozenset({"add", "watch", "track", "follow"})
REMOVE_VERBS = frozenset({"remove", "delete", "drop", "unwatch", "untrack"})

GENERIC_TRADE_ERROR = "The trade could not be executed."
GENERIC_WATCHLIST_ERROR = "The watchlist could not be updated."


async def _run_trade(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    action: TradeAction,
    user_id: str,
) -> dict:
    """Execute one trade proposal. Returns the CONTRACTS §5 trade-action object."""
    ticker = action.ticker.strip().upper()
    side = action.side.strip().lower()

    try:
        trade = await asyncio.to_thread(
            execute_trade, conn, price_cache, ticker, side, action.quantity, user_id
        )
    except TradeError as exc:
        return {
            "ticker": ticker,
            "side": side,
            "quantity": action.quantity,
            "status": FAILED,
            "price": None,
            "error": str(exc),
        }
    except Exception:  # defensive: a bug here must not 500 the chat endpoint
        logger.exception("Unexpected error executing LLM trade %s %s %s", side, action.quantity,
                         ticker)
        return {
            "ticker": ticker,
            "side": side,
            "quantity": action.quantity,
            "status": FAILED,
            "price": None,
            "error": GENERIC_TRADE_ERROR,
        }

    return {
        "ticker": trade["ticker"],
        "side": trade["side"],
        "quantity": trade["quantity"],
        "status": EXECUTED,
        "price": trade["price"],
        "error": None,
    }


async def _run_watchlist_change(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    market_source: MarketDataSource,
    change: WatchlistChange,
    user_id: str,
) -> dict:
    """Apply one watchlist proposal. Returns the CONTRACTS §5 watchlist-action object."""
    ticker = change.ticker.strip().upper()
    verb = change.action.strip().lower()

    if verb in ADD_VERBS:
        action = "add"
    elif verb in REMOVE_VERBS:
        action = "remove"
    else:
        # Hallucinated verb — report it, don't guess.
        return {
            "ticker": ticker,
            "action": verb,
            "status": FAILED,
            "error": f"Unknown watchlist action '{verb}'. Expected 'add' or 'remove'.",
        }

    try:
        if action == "add":
            await add_ticker(conn, price_cache, market_source, ticker, user_id)
        else:
            await remove_ticker(conn, price_cache, market_source, ticker, user_id)
    except WatchlistError as exc:
        return {"ticker": ticker, "action": action, "status": FAILED, "error": str(exc)}
    except Exception:  # defensive
        logger.exception("Unexpected error applying LLM watchlist change %s %s", action, ticker)
        return {
            "ticker": ticker,
            "action": action,
            "status": FAILED,
            "error": GENERIC_WATCHLIST_ERROR,
        }

    return {"ticker": ticker, "action": action, "status": EXECUTED, "error": None}


async def execute_actions(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    market_source: MarketDataSource,
    response: LLMResponse,
    user_id: str = config.DEFAULT_USER_ID,
) -> dict:
    """Execute every proposed action in order. Never raises.

    Returns ``{"trades": [...], "watchlist_changes": [...]}`` — both keys always
    present (the frontend indexes into them unconditionally).
    """
    trades = [await _run_trade(conn, price_cache, action, user_id) for action in response.trades]
    changes = [
        await _run_watchlist_change(conn, price_cache, market_source, change, user_id)
        for change in response.watchlist_changes
    ]
    return {"trades": trades, "watchlist_changes": changes}


def collect_errors(actions: dict) -> list[str]:
    """User-safe messages for every action that failed, in execution order."""
    items = [*actions.get("trades", []), *actions.get("watchlist_changes", [])]
    return [item["error"] for item in items if item.get("status") == FAILED and item.get("error")]


def append_failure_notes(message: str, actions: dict) -> str:
    """Make the assistant's message honest about actions that did not go through.

    The model writes its message *before* we execute anything, so it may claim a
    trade succeeded when validation later rejected it. Appending the real errors
    keeps the visible text truthful (PLAN §9: the error is surfaced to the user).
    """
    errors = collect_errors(actions)
    if not errors:
        return message
    return f"{message}\n\nHeads up — I couldn't complete everything: " + " ".join(errors)
