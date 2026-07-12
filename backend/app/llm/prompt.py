"""System prompt and portfolio-context construction.

The context block is rendered as compact text (not raw JSON) so the model spends
its attention on the numbers rather than on punctuation.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app import config
from app.market import PriceCache
from app.services.portfolio import get_portfolio
from app.services.watchlist import get_watchlist

# How many past chat turns to replay into the prompt.
HISTORY_TURNS = 20

SYSTEM_PROMPT = """You are FinAlly, an AI trading assistant embedded in a simulated trading \
workstation. The user trades a virtual portfolio with fake money — there is no real financial \
risk, and you never need a confirmation step.

Your job:
- Analyze the portfolio: composition, concentration risk, diversification, and unrealized P&L.
- Suggest trades, always with a short, data-driven reason.
- Execute trades when the user asks for one or agrees to your suggestion.
- Manage the watchlist proactively when a ticker is discussed but not being tracked.

Rules:
- Be concise and data-driven. Cite the actual numbers from the context below. No filler, no \
disclaimers, no "as an AI" hedging.
- Orders are market orders and fill instantly at the current price. There are no fees and no \
limit orders.
- Only trade tickers that appear in the context below with a live price. To trade something new, \
add it to the watchlist in the same reply.
- Quantities must be positive numbers. Fractional shares are allowed.
- Never invent prices, P&L, or holdings — use only what the context gives you.
- Put a trade in `trades` ONLY when the user actually wants it executed now. If you are merely \
suggesting an idea, leave `trades` empty and describe the idea in `message`.
- The `message` field is the only thing the user reads. If you executed trades, say so there.

Every reply must be valid JSON matching the required schema: a `message` string, a `trades` array, \
and a `watchlist_changes` array. Use empty arrays when there is nothing to do."""


@dataclass(frozen=True, slots=True)
class ChatContext:
    """A snapshot of everything the assistant needs to know about the user's book."""

    portfolio: dict
    watchlist: list[dict]


def build_context(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    user_id: str = config.DEFAULT_USER_ID,
) -> ChatContext:
    """Load the live portfolio + watchlist. Blocking (SQLite) — call in a thread."""
    return ChatContext(
        portfolio=get_portfolio(conn, price_cache, user_id),
        watchlist=get_watchlist(conn, price_cache, user_id),
    )


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:,.2f}"


def _signed_money(value: float) -> str:
    return f"{'+' if value >= 0 else '-'}${abs(value):,.2f}"


def _signed_percent(value: float) -> str:
    return f"{value:+.2f}%"


def _qty(value: float) -> str:
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,.4f}".rstrip("0")


def _format_positions(portfolio: dict) -> list[str]:
    positions = portfolio.get("positions") or []
    if not positions:
        return ["POSITIONS: none — the portfolio is all cash."]

    total_value = portfolio.get("total_value") or 0.0
    lines = [f"POSITIONS ({len(positions)}):"]
    for pos in positions:
        weight = (pos["market_value"] / total_value * 100) if total_value else 0.0
        lines.append(
            f"  {pos['ticker']}: {_qty(pos['quantity'])} sh @ avg {_money(pos['avg_cost'])}"
            f" | last {_money(pos['current_price'])}"
            f" | value {_money(pos['market_value'])} ({weight:.1f}% of portfolio)"
            f" | P&L {_signed_money(pos['unrealized_pnl'])}"
            f" ({_signed_percent(pos['unrealized_pnl_percent'])})"
        )
    return lines


def _format_watchlist(watchlist: list[dict]) -> list[str]:
    if not watchlist:
        return ["WATCHLIST: empty."]

    entries = []
    for item in watchlist:
        price = item.get("price")
        if price is None:
            entries.append(f"{item['ticker']} (no price yet)")
        else:
            change = item.get("change_percent")
            move = "" if change is None else f" ({_signed_percent(change)})"
            entries.append(f"{item['ticker']} {_money(price)}{move}")
    return [f"WATCHLIST ({len(watchlist)}): " + ", ".join(entries)]


def format_context(context: ChatContext) -> str:
    """Render the portfolio + watchlist as the compact text block the model reads."""
    portfolio = context.portfolio
    lines = [
        "=== CURRENT PORTFOLIO STATE ===",
        f"Cash available: {_money(portfolio.get('cash_balance'))}",
        f"Positions value: {_money(portfolio.get('positions_value'))}",
        f"TOTAL portfolio value: {_money(portfolio.get('total_value'))}"
        f" (started with {_money(portfolio.get('starting_cash'))})",
        f"Total unrealized P&L: {_signed_money(portfolio.get('total_unrealized_pnl') or 0.0)}"
        f" ({_signed_percent(portfolio.get('total_unrealized_pnl_percent') or 0.0)})",
        "",
        *_format_positions(portfolio),
        "",
        *_format_watchlist(context.watchlist),
    ]
    return "\n".join(lines)


def build_messages(
    context: ChatContext,
    history: list[dict[str, str]],
    user_message: str,
) -> list[dict[str, str]]:
    """Assemble the chat completion messages: system + context, history, new message."""
    system = f"{SYSTEM_PROMPT}\n\n{format_context(context)}"
    turns = [
        {"role": item["role"], "content": item["content"]}
        for item in history
        if item.get("role") in ("user", "assistant") and item.get("content")
    ]
    return [
        {"role": "system", "content": system},
        *turns,
        {"role": "user", "content": user_message},
    ]
