"""Portfolio service: valuation, trade execution, snapshots.

Trades are market orders: instant fill at the latest cached price, no fees, no
partial fills. All money is stored unrounded (REAL) except trade ``price``, which
is rounded to 2dp at execution time; rounding elsewhere is display-only.
"""

from __future__ import annotations

import math
import sqlite3
import uuid

from app import config
from app.db.database import utc_now_iso
from app.market import PriceCache

# Fractional shares make exact float comparisons unsafe. A position whose
# quantity falls within this epsilon of zero is considered fully closed, and a
# sell/buy is allowed to exceed the available shares/cash by this much to absorb
# accumulated float error (e.g. selling back exactly what you bought).
EPSILON = 1e-9

VALID_SIDES = ("buy", "sell")


class TradeError(Exception):
    """A trade failed validation. The message is user-safe (the LLM relays it verbatim)."""


def _fmt_money(value: float) -> str:
    """1234.5 -> '1,234.50' (for user-facing error messages)."""
    return f"{value:,.2f}"


def _fmt_qty(value: float) -> str:
    """3.0 -> '3', 2.5 -> '2.5' (for user-facing error messages)."""
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _normalize_ticker(ticker: str) -> str:
    return (ticker or "").strip().upper()


def _ensure_profile(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    """Fetch the user's profile row, creating it with the starting cash if absent."""
    row = conn.execute(
        "SELECT id, cash_balance FROM users_profile WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO users_profile (id, cash_balance, created_at) VALUES (?, ?, ?)",
            (user_id, config.STARTING_CASH, utc_now_iso()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, cash_balance FROM users_profile WHERE id = ?", (user_id,)
        ).fetchone()
    return row


def _get_cash(conn: sqlite3.Connection, user_id: str) -> float:
    return float(_ensure_profile(conn, user_id)["cash_balance"])


def _get_position(conn: sqlite3.Connection, user_id: str, ticker: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, ticker, quantity, avg_cost FROM positions WHERE user_id = ? AND ticker = ?",
        (user_id, ticker),
    ).fetchone()


def _value_positions(
    conn: sqlite3.Connection, price_cache: PriceCache, user_id: str
) -> tuple[list[dict], float, float, float]:
    """Value every open position.

    Returns (positions, positions_value, total_pnl, total_cost_basis) with raw
    (unrounded) floats. A position with no cached price falls back to its cost
    basis: market_value == cost, pnl == 0 — never null.
    """
    rows = conn.execute(
        "SELECT ticker, quantity, avg_cost FROM positions "
        "WHERE user_id = ? ORDER BY ticker ASC",
        (user_id,),
    ).fetchall()

    positions: list[dict] = []
    positions_value = 0.0
    total_pnl = 0.0
    total_cost_basis = 0.0

    for row in rows:
        ticker = row["ticker"]
        quantity = float(row["quantity"])
        avg_cost = float(row["avg_cost"])
        cost_basis = quantity * avg_cost
        price = price_cache.get_price(ticker)

        if price is None:
            market_value = cost_basis
            pnl = 0.0
            pnl_percent = 0.0
        else:
            market_value = quantity * price
            pnl = market_value - cost_basis
            pnl_percent = (pnl / cost_basis * 100) if cost_basis else 0.0

        positions.append(
            {
                "ticker": ticker,
                "quantity": quantity,
                "avg_cost": round(avg_cost, 2),
                "current_price": price,
                "market_value": round(market_value, 2),
                "unrealized_pnl": round(pnl, 2),
                "unrealized_pnl_percent": round(pnl_percent, 3),
            }
        )
        positions_value += market_value
        total_pnl += pnl
        total_cost_basis += cost_basis

    return positions, positions_value, total_pnl, total_cost_basis


def _total_value(conn: sqlite3.Connection, price_cache: PriceCache, user_id: str) -> float:
    """Cash + market value of all positions, unrounded."""
    _, positions_value, _, _ = _value_positions(conn, price_cache, user_id)
    return _get_cash(conn, user_id) + positions_value


def get_portfolio(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    user_id: str = config.DEFAULT_USER_ID,
) -> dict:
    """Build the GET /api/portfolio body (CONTRACTS §5)."""
    cash = _get_cash(conn, user_id)
    positions, positions_value, total_pnl, total_cost_basis = _value_positions(
        conn, price_cache, user_id
    )
    total_pnl_percent = (total_pnl / total_cost_basis * 100) if total_cost_basis else 0.0

    return {
        "cash_balance": round(cash, 2),
        "positions": positions,
        "positions_value": round(positions_value, 2),
        "total_value": round(cash + positions_value, 2),
        "total_unrealized_pnl": round(total_pnl, 2),
        "total_unrealized_pnl_percent": round(total_pnl_percent, 3),
        "starting_cash": config.STARTING_CASH,
    }


def record_snapshot(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    user_id: str = config.DEFAULT_USER_ID,
) -> None:
    """Append a portfolio_snapshots row with the current total value."""
    conn.execute(
        "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
        "VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), user_id, _total_value(conn, price_cache, user_id), utc_now_iso()),
    )
    conn.commit()


def get_history(
    conn: sqlite3.Connection,
    user_id: str = config.DEFAULT_USER_ID,
    limit: int = 500,
) -> list[dict]:
    """Return the most recent `limit` snapshots, oldest first."""
    limit = max(1, int(limit))
    rows = conn.execute(
        """
        SELECT total_value, recorded_at FROM (
            SELECT total_value, recorded_at, rowid AS rid
            FROM portfolio_snapshots
            WHERE user_id = ?
            ORDER BY recorded_at DESC, rid DESC
            LIMIT ?
        )
        ORDER BY recorded_at ASC, rid ASC
        """,
        (user_id, limit),
    ).fetchall()
    return [
        {"total_value": float(row["total_value"]), "recorded_at": row["recorded_at"]}
        for row in rows
    ]


def _validate_trade(side: str, quantity: float) -> tuple[str, float]:
    """Normalize and validate side + quantity. Raises TradeError."""
    normalized_side = (side or "").strip().lower()
    if normalized_side not in VALID_SIDES:
        raise TradeError("Side must be 'buy' or 'sell'.")

    try:
        qty = float(quantity)
    except (TypeError, ValueError):
        raise TradeError("Quantity must be greater than zero.") from None

    if math.isnan(qty) or math.isinf(qty) or qty <= 0:
        raise TradeError("Quantity must be greater than zero.")

    return normalized_side, qty


def execute_trade(
    conn: sqlite3.Connection,
    price_cache: PriceCache,
    ticker: str,
    side: str,
    quantity: float,
    user_id: str = config.DEFAULT_USER_ID,
) -> dict:
    """Execute a market order at the latest cached price.

    Validates ticker, quantity, and sufficient cash (buy) / shares (sell), then
    updates the position, cash balance, and trade log atomically. Records a
    portfolio snapshot immediately after.

    Raises TradeError (user-safe message) on any validation failure.
    Returns {"id", "ticker", "side", "quantity", "price", "executed_at"}.
    """
    symbol = _normalize_ticker(ticker)
    side, qty = _validate_trade(side, quantity)

    raw_price = price_cache.get_price(symbol) if symbol else None
    if raw_price is None:
        raise TradeError(f"Unknown ticker '{symbol}' — no price available.")
    price = round(float(raw_price), 2)

    cash = _get_cash(conn, user_id)
    position = _get_position(conn, user_id, symbol)
    held = float(position["quantity"]) if position else 0.0
    now = utc_now_iso()
    notional = price * qty

    if side == "buy":
        if notional > cash + EPSILON:
            raise TradeError(
                f"Insufficient cash: need ${_fmt_money(notional)}, have ${_fmt_money(cash)}."
            )
        new_cash = cash - notional
        new_qty = held + qty
        # Weighted average cost across the old basis and this fill.
        old_basis = held * float(position["avg_cost"]) if position else 0.0
        new_avg_cost = (old_basis + notional) / new_qty
    else:
        if qty > held + EPSILON:
            raise TradeError(
                f"Insufficient shares: tried to sell {_fmt_qty(qty)} {symbol}, "
                f"hold {_fmt_qty(held)}."
            )
        new_cash = cash + notional
        new_qty = held - qty
        # Selling never changes the cost basis of the remaining shares.
        new_avg_cost = float(position["avg_cost"]) if position else 0.0

    try:
        with conn:  # commits on success, rolls back on exception
            if side == "sell" and new_qty <= EPSILON:
                # Fully closed — drop the row rather than leaving float dust behind.
                conn.execute(
                    "DELETE FROM positions WHERE user_id = ? AND ticker = ?", (user_id, symbol)
                )
            elif position:
                conn.execute(
                    "UPDATE positions SET quantity = ?, avg_cost = ?, updated_at = ? "
                    "WHERE user_id = ? AND ticker = ?",
                    (new_qty, new_avg_cost, now, user_id, symbol),
                )
            else:
                conn.execute(
                    "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), user_id, symbol, new_qty, new_avg_cost, now),
                )

            conn.execute(
                "UPDATE users_profile SET cash_balance = ? WHERE id = ?", (new_cash, user_id)
            )

            trade_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (trade_id, user_id, symbol, side, qty, price, now),
            )
    except sqlite3.Error as exc:  # pragma: no cover - defensive
        raise TradeError(f"Trade failed: {exc}") from exc

    # Snapshot the post-trade portfolio value (PLAN §7: on every trade).
    record_snapshot(conn, price_cache, user_id)

    return {
        "id": trade_id,
        "ticker": symbol,
        "side": side,
        "quantity": qty,
        "price": price,
        "executed_at": now,
    }
