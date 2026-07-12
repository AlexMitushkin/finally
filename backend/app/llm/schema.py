"""Structured-output schema for the chat assistant, plus a tolerant parser.

Two audiences, one set of models:

* **The provider** sees these as a strict JSON schema (``response_format``), with
  enums that constrain ``side`` and ``action``.
* **We** parse the model's reply with :func:`parse_response`, which never raises.
  The field types are deliberately loose (``str``, not ``Literal``) so a
  hallucinated verb or a negative quantity survives parsing and is rejected by
  the *real* validators in the services layer — which produces a user-safe
  "failed" action instead of a 500.
"""

from __future__ import annotations

import json
import math
from typing import Any

from pydantic import BaseModel, Field

TRADE_SIDES: tuple[str, ...] = ("buy", "sell")
WATCHLIST_ACTIONS: tuple[str, ...] = ("add", "remove")

# A well-behaved model emits one or two actions. Anything beyond this is a
# runaway loop, not an intent — cap it rather than executing 500 trades.
MAX_ACTIONS = 10

# Shown when the model returns nothing at all, or JSON with no usable message.
EMPTY_RESPONSE_MESSAGE = "I wasn't able to generate a response. Please try again."
ACTIONS_ONLY_MESSAGE = "Done."


class TradeAction(BaseModel):
    """A market order the assistant wants to execute."""

    ticker: str = Field(description="Uppercase ticker symbol, e.g. 'AAPL'.")
    side: str = Field(
        description="Either 'buy' or 'sell'.",
        json_schema_extra={"enum": list(TRADE_SIDES)},
    )
    quantity: float = Field(description="Number of shares to trade. Must be greater than zero.")


class WatchlistChange(BaseModel):
    """A watchlist modification the assistant wants to make."""

    ticker: str = Field(description="Uppercase ticker symbol, e.g. 'PYPL'.")
    action: str = Field(
        description="Either 'add' or 'remove'.",
        json_schema_extra={"enum": list(WATCHLIST_ACTIONS)},
    )


class LLMResponse(BaseModel):
    """The full structured reply (PLAN §9). This class *is* the response_format."""

    message: str = Field(description="The conversational reply shown to the user.")
    trades: list[TradeAction] = Field(
        default_factory=list,
        description="Trades to execute immediately. Empty if the user did not ask to trade.",
    )
    watchlist_changes: list[WatchlistChange] = Field(
        default_factory=list,
        description="Watchlist edits to apply. Empty if none are needed.",
    )

    @property
    def has_actions(self) -> bool:
        return bool(self.trades or self.watchlist_changes)


def _strip_code_fence(text: str) -> str:
    """Remove a ```json ... ``` wrapper if the model added one."""
    if not text.startswith("```"):
        return text
    body = text[3:]
    newline = body.find("\n")
    if newline != -1 and body[:newline].strip().lower() in {"json", ""}:
        body = body[newline + 1 :]
    if body.rstrip().endswith("```"):
        body = body.rstrip()[:-3]
    return body.strip()


def _load_json_object(text: str) -> dict[str, Any] | None:
    """Parse `text` as a JSON object, tolerating prose wrapped around it."""
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        return data

    # The model may have chatted before/after the JSON — grab the outermost braces.
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        candidate = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return candidate if isinstance(candidate, dict) else None


def _as_list(value: Any) -> list[Any]:
    """Coerce to a list. A bare object becomes a one-item list; junk becomes empty."""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


def _coerce_str(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value).strip()
    return ""


def _coerce_quantity(value: Any) -> float:
    """Best-effort float. Anything unusable becomes 0.0, which the trade validator rejects."""
    if isinstance(value, bool):
        return 0.0
    try:
        qty = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(qty) or math.isinf(qty):
        return 0.0
    return qty


def _coerce_trade(item: Any) -> TradeAction | None:
    if not isinstance(item, dict):
        return None
    return TradeAction(
        ticker=_coerce_str(item.get("ticker")).upper(),
        side=_coerce_str(item.get("side")).lower(),
        quantity=_coerce_quantity(item.get("quantity")),
    )


def _coerce_watchlist_change(item: Any) -> WatchlistChange | None:
    if not isinstance(item, dict):
        return None
    return WatchlistChange(
        ticker=_coerce_str(item.get("ticker")).upper(),
        action=_coerce_str(item.get("action")).lower(),
    )


def parse_response(raw: str | None) -> LLMResponse:
    """Turn raw model output into an :class:`LLMResponse`. Never raises.

    Degradation ladder:
    1. Clean JSON object -> parsed, with per-item coercion.
    2. JSON wrapped in a code fence or prose -> extracted, then as above.
    3. Not JSON at all -> the model just talked; show its text as the message.
    4. Nothing at all -> a fixed fallback message, no actions.
    """
    text = _strip_code_fence((raw or "").strip())
    if not text:
        return LLMResponse(message=EMPTY_RESPONSE_MESSAGE)

    data = _load_json_object(text)
    if data is None:
        return LLMResponse(message=text)

    trades = [t for item in _as_list(data.get("trades")) if (t := _coerce_trade(item))]
    changes = [
        c
        for item in _as_list(data.get("watchlist_changes"))
        if (c := _coerce_watchlist_change(item))
    ]
    trades = trades[:MAX_ACTIONS]
    changes = changes[:MAX_ACTIONS]

    message = _coerce_str(data.get("message"))
    if not message:
        message = ACTIONS_ONLY_MESSAGE if (trades or changes) else EMPTY_RESPONSE_MESSAGE

    return LLMResponse(message=message, trades=trades, watchlist_changes=changes)
