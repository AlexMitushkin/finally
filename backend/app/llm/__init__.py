"""LLM chat assistant: structured outputs, prompt building, and auto-execution.

Public surface used by ``app/api/chat.py``:

    create_llm_client()     -> LLMClient (live LiteLLM/Cerebras or deterministic mock)
    LLMUnavailableError     -> the only failure that becomes a 503
    build_context/messages  -> portfolio state + history -> chat messages
    execute_actions()       -> runs the model's trades/watchlist edits through the
                               same validators as manual actions
"""

from __future__ import annotations

from app.llm.client import (
    MODEL,
    LiteLLMClient,
    LLMClient,
    LLMUnavailableError,
    MockLLMClient,
    create_llm_client,
)
from app.llm.executor import append_failure_notes, collect_errors, execute_actions
from app.llm.history import load_messages, load_turns, save_exchange
from app.llm.prompt import (
    HISTORY_TURNS,
    SYSTEM_PROMPT,
    ChatContext,
    build_context,
    build_messages,
    format_context,
)
from app.llm.schema import LLMResponse, TradeAction, WatchlistChange, parse_response

__all__ = [
    "HISTORY_TURNS",
    "MODEL",
    "SYSTEM_PROMPT",
    "ChatContext",
    "LLMClient",
    "LLMResponse",
    "LLMUnavailableError",
    "LiteLLMClient",
    "MockLLMClient",
    "TradeAction",
    "WatchlistChange",
    "append_failure_notes",
    "build_context",
    "build_messages",
    "collect_errors",
    "create_llm_client",
    "execute_actions",
    "format_context",
    "load_messages",
    "load_turns",
    "parse_response",
    "save_exchange",
]
