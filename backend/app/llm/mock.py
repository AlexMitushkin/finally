"""Deterministic mock assistant (``LLM_MOCK=true``).

No network, no randomness: the same message always produces the same response.
It parses obvious intents ("buy 5 AAPL", "add NVDA to my watchlist", "how is my
portfolio doing?") into *real* structured actions, so the auto-execution path,
the trade validators, and the UI are all exercised end-to-end in E2E tests.

The returned actions are only *proposals* — they go through exactly the same
validation as a live model's, so "buy 999 NVDA" still comes back as a failed
action with an insufficient-cash message.
"""

from __future__ import annotations

import re

from app.llm.prompt import ChatContext
from app.llm.schema import LLMResponse, TradeAction, WatchlistChange

# Common company names the user might use instead of a symbol.
COMPANY_TICKERS: dict[str, str] = {
    "apple": "AAPL",
    "alphabet": "GOOGL",
    "google": "GOOGL",
    "microsoft": "MSFT",
    "amazon": "AMZN",
    "tesla": "TSLA",
    "nvidia": "NVDA",
    "meta": "META",
    "facebook": "META",
    "netflix": "NFLX",
    "visa": "V",
    "jpmorgan": "JPM",
}

_SYMBOL = r"[A-Za-z][A-Za-z.\-]{0,5}"
_QTY = r"\d+(?:\.\d+)?"
_SIDE = r"(?P<side>buy|buying|purchase|sell|selling)"
# "buy me 10 ...", "sell us 3 ..." — filler between the verb and the quantity.
_FILLER = r"(?:(?:me|us|my|a|an|the)\s+)?"

# "buy 5 AAPL", "sell 2.5 shares of tesla", "buy me 10 shares of nvidia"
TRADE_QTY_FIRST = re.compile(
    rf"\b{_SIDE}\s+{_FILLER}"
    rf"(?P<qty>{_QTY})\s*"
    rf"(?:shares?\s*)?(?:of\s+)?(?:the\s+)?"
    rf"(?P<symbol>{_SYMBOL})\b",
    re.IGNORECASE,
)
# "buy AAPL 5", "sell TSLA 2"
TRADE_SYMBOL_FIRST = re.compile(
    rf"\b{_SIDE}\s+(?P<symbol>{_SYMBOL})\s+(?P<qty>{_QTY})\b",
    re.IGNORECASE,
)

# Words that can sit where a symbol is expected but are obviously not tickers.
# ("V" is a real ticker, so the list is deliberately narrow.)
STOPWORDS = frozenset(
    {"ME", "US", "MY", "THE", "AN", "SOME", "MORE", "ALL", "IT", "SHARE", "SHARES",
     "STOCK", "STOCKS", "OF", "WORTH", "AND", "TO", "FOR"}
)

WATCH_ADD = re.compile(rf"\b(?:add|watch|track|follow)\s+(?:the\s+)?(?P<symbol>{_SYMBOL})\b", re.I)
WATCH_REMOVE = re.compile(
    rf"\b(?:remove|delete|drop|unwatch|untrack)\s+(?:the\s+)?(?P<symbol>{_SYMBOL})\b", re.I
)

PORTFOLIO_WORDS = (
    "portfolio",
    "position",
    "holding",
    "cash",
    "balance",
    "p&l",
    "pnl",
    "profit",
    "loss",
    "worth",
    "doing",
    "risk",
    "diversif",
    "concentrat",
    "exposure",
    "allocat",
    "analy",
    "summar",
    "perform",
)

GREETING_WORDS = ("hi", "hello", "hey", "yo", "sup", "howdy")

DEFAULT_REPLY = (
    "I'm FinAlly, your trading assistant (running in mock mode). Ask me about your portfolio, "
    "or tell me what to trade — for example \"buy 5 AAPL\" or \"add NVDA to my watchlist\"."
)


def _resolve_symbol(raw: str) -> str:
    """Map a company name to its ticker; otherwise uppercase the symbol as-is.

    An unrecognized symbol is passed through deliberately: the trade validator
    will reject it with "Unknown ticker 'XYZ' — no price available.", which is
    exactly the user-facing behavior we want to exercise.
    """
    return COMPANY_TICKERS.get(raw.strip().lower(), raw.strip().upper())


def _normalize_side(raw: str) -> str:
    return "sell" if raw.lower().startswith("sell") else "buy"


def _parse_trade(text: str) -> TradeAction | None:
    """First plausible trade in the message, skipping filler words that look like symbols."""
    for pattern in (TRADE_QTY_FIRST, TRADE_SYMBOL_FIRST):
        for match in pattern.finditer(text):
            ticker = _resolve_symbol(match.group("symbol"))
            if ticker in STOPWORDS:
                continue
            return TradeAction(
                ticker=ticker,
                side=_normalize_side(match.group("side")),
                quantity=float(match.group("qty")),
            )
    return None


def _parse_watchlist_change(text: str) -> WatchlistChange | None:
    """Only fires when the message is actually about the watchlist."""
    lowered = text.lower()
    if "watchlist" not in lowered and not re.search(r"\b(watch|track|follow|unwatch)\b", lowered):
        return None

    for pattern, action in ((WATCH_REMOVE, "remove"), (WATCH_ADD, "add")):
        for match in pattern.finditer(text):
            ticker = _resolve_symbol(match.group("symbol"))
            if ticker in STOPWORDS:
                continue
            return WatchlistChange(ticker=ticker, action=action)
    return None


def _describe_trade(trade: TradeAction) -> str:
    verb = "Buying" if trade.side == "buy" else "Selling"
    qty = int(trade.quantity) if trade.quantity.is_integer() else trade.quantity
    unit = "share" if qty == 1 else "shares"
    return f"{verb} {qty} {unit} of {trade.ticker} at the current market price."


def _pre_order_note(context: ChatContext) -> str:
    """Context to attach to an action confirmation.

    Deliberately phrased as *pre-order* state: like a real model, the mock writes its
    message before the trade is executed, so it must not describe the post-trade book.
    """
    portfolio = context.portfolio
    cash = portfolio.get("cash_balance") or 0.0
    count = len(portfolio.get("positions") or [])
    if count == 0:
        return f"Before this order you hold ${cash:,.2f} in cash and no open positions."
    return (
        f"Before this order: ${cash:,.2f} in cash across "
        f"{count} position{'s' if count != 1 else ''}."
    )


def _portfolio_summary(context: ChatContext) -> str:
    portfolio = context.portfolio
    cash = portfolio.get("cash_balance") or 0.0
    total = portfolio.get("total_value") or 0.0
    pnl = portfolio.get("total_unrealized_pnl") or 0.0
    pnl_pct = portfolio.get("total_unrealized_pnl_percent") or 0.0
    positions = portfolio.get("positions") or []

    if not positions:
        return (
            f"Your portfolio is worth ${total:,.2f}, all of it in cash (${cash:,.2f}). "
            f"You have no open positions yet — you're watching "
            f"{len(context.watchlist)} tickers, so pick one and I'll place the order."
        )

    biggest = max(positions, key=lambda p: p["market_value"])
    weight = (biggest["market_value"] / total * 100) if total else 0.0
    names = ", ".join(f"{p['ticker']} ({p['unrealized_pnl']:+,.2f})" for p in positions)
    return (
        f"Total value ${total:,.2f} — ${cash:,.2f} cash and "
        f"{len(positions)} position{'s' if len(positions) != 1 else ''}. "
        f"Unrealized P&L {pnl:+,.2f} ({pnl_pct:+.2f}%). "
        f"Holdings: {names}. "
        f"Largest position is {biggest['ticker']} at {weight:.1f}% of the portfolio"
        f"{' — that is a concentrated book.' if weight > 40 else '.'}"
    )


def _watchlist_summary(context: ChatContext) -> str:
    if not context.watchlist:
        return "Your watchlist is empty. Tell me a ticker to add and I'll start tracking it."
    entries = ", ".join(
        f"{item['ticker']}"
        + ("" if item.get("price") is None else f" ${item['price']:,.2f}")
        for item in context.watchlist
    )
    return f"You're watching {len(context.watchlist)} tickers: {entries}."


def generate_mock_response(user_message: str, context: ChatContext) -> LLMResponse:
    """Deterministically turn a user message into a structured response."""
    text = (user_message or "").strip()
    lowered = text.lower()

    trade = _parse_trade(text)
    change = _parse_watchlist_change(text)

    parts: list[str] = []
    if trade is not None:
        parts.append(_describe_trade(trade))
    if change is not None:
        verb = "Adding" if change.action == "add" else "Removing"
        preposition = "to" if change.action == "add" else "from"
        parts.append(f"{verb} {change.ticker} {preposition} your watchlist.")

    if parts:
        # An explicit action was requested — confirm it and add pre-order context.
        parts.append(_pre_order_note(context))
        message = " ".join(parts)
    elif any(word in lowered for word in PORTFOLIO_WORDS):
        message = _portfolio_summary(context)
    elif "watchlist" in lowered or "watching" in lowered:
        message = _watchlist_summary(context)
    elif lowered.strip("!?. ") in GREETING_WORDS:
        message = (
            "Hello — FinAlly here (mock mode). "
            + _portfolio_summary(context)
            + " What would you like to do?"
        )
    else:
        message = DEFAULT_REPLY

    return LLMResponse(
        message=message,
        trades=[trade] if trade is not None else [],
        watchlist_changes=[change] if change is not None else [],
    )
