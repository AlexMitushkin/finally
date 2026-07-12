"""Health check endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["system"])


def _source_name(source: object | None) -> str:
    """Human-readable market source name: 'simulator', 'massive', or 'none'."""
    if source is None:
        return "none"
    name = type(source).__name__.lower()
    if "massive" in name:
        return "massive"
    if "simulator" in name:
        return "simulator"
    return name


@router.get("/health")
def health(request: Request) -> dict:
    """Liveness probe: also reports the active market source and ticker count."""
    source = getattr(request.app.state, "market_source", None)
    tickers = len(source.get_tickers()) if source is not None else 0
    return {
        "status": "ok",
        "market_source": _source_name(source),
        "tickers": tickers,
    }
