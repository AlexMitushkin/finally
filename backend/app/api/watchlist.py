"""Watchlist endpoints.

GET is sync (threadpooled DB read). POST/DELETE are async because they await the
market data source; their DB work is a single small statement, which is fine to
run inline on the event loop.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.db.database import get_db
from app.market import MarketDataSource, PriceCache
from app.services import watchlist as watchlist_service
from app.state import get_market_source, get_price_cache

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


class AddTickerRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=10)


def _http_error(exc: watchlist_service.WatchlistError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if exc.not_found else status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


@router.get("")
def read_watchlist(
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
) -> dict:
    """Watched tickers with their latest prices."""
    return {"watchlist": watchlist_service.get_watchlist(conn, price_cache)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_watchlist_ticker(
    body: AddTickerRequest,
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
    market_source: MarketDataSource = Depends(get_market_source),
) -> dict:
    """Add a ticker to the watchlist and start streaming its price."""
    try:
        return await watchlist_service.add_ticker(
            conn, price_cache, market_source, ticker=body.ticker
        )
    except watchlist_service.WatchlistError as exc:
        raise _http_error(exc) from exc


@router.delete("/{ticker}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist_ticker(
    ticker: str,
    conn: sqlite3.Connection = Depends(get_db),
    price_cache: PriceCache = Depends(get_price_cache),
    market_source: MarketDataSource = Depends(get_market_source),
) -> Response:
    """Remove a ticker from the watchlist and stop streaming its price."""
    try:
        await watchlist_service.remove_ticker(conn, price_cache, market_source, ticker=ticker)
    except watchlist_service.WatchlistError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
