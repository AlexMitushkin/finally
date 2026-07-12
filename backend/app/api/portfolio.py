"""Portfolio and trading endpoints.

Handlers are sync ``def``: FastAPI runs them in a threadpool, so blocking SQLite
calls never stall the event loop (which serves the SSE price stream).
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.db.database import get_db
from app.market import PriceCache
from app.services import portfolio as portfolio_service
from app.state import get_price_cache

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


class TradeRequest(BaseModel):
    """Market order. Quantity may be fractional."""

    ticker: str = Field(..., min_length=1, max_length=10)
    side: str = Field(..., description="'buy' or 'sell'")
    quantity: float = Field(..., description="Number of shares; must be > 0")


@router.get("")
def read_portfolio(
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
) -> dict:
    """Cash, positions with live P&L, and total portfolio value."""
    return portfolio_service.get_portfolio(conn, price_cache)


@router.post("/trade")
def create_trade(
    body: TradeRequest,
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
) -> dict:
    """Execute a market order at the current price and return the updated portfolio."""
    try:
        trade = portfolio_service.execute_trade(
            conn,
            price_cache,
            ticker=body.ticker,
            side=body.side,
            quantity=body.quantity,
        )
    except portfolio_service.TradeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "trade": trade,
        "portfolio": portfolio_service.get_portfolio(conn, price_cache),
    }


@router.get("/history")
def read_history(
    limit: int = Query(500, ge=1, le=5000),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Portfolio value snapshots over time, oldest first (for the P&L chart)."""
    return {"snapshots": portfolio_service.get_history(conn, limit=limit)}
