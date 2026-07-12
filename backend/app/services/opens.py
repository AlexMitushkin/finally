"""Session-open prices — the denominator for the watchlist's daily change %.

The market data subsystem (``app.market``) is frozen and does not retain a ticker's
first price, so we record it here instead: the first price this process ever observes
for a ticker is its "session open".

Deliberately a process-global registry rather than a parameter: ``get_watchlist`` /
``add_ticker`` / ``remove_ticker`` have signatures the LLM executor calls directly
(CONTRACTS §4), and threading an extra argument through would break them.

An open is written **once and never overwritten**, so a ticker that is removed from the
watchlist and re-added keeps its original open for the life of the process — the daily
change stays anchored to the same baseline the sparkline is drawn against.
"""

from __future__ import annotations

import threading

from app.market import PriceCache


class OpenPriceRegistry:
    """Thread-safe, write-once map of ticker -> first observed price."""

    def __init__(self) -> None:
        self._opens: dict[str, float] = {}
        self._lock = threading.Lock()

    def observe(self, ticker: str, price: float | None) -> float | None:
        """Record `price` as `ticker`'s open if it has none yet. Returns the open.

        A no-op for a `None` price (no tick yet) — the open stays unset until the
        ticker actually trades.
        """
        if price is None:
            with self._lock:
                return self._opens.get(ticker)
        with self._lock:
            return self._opens.setdefault(ticker, price)

    def observe_cache(self, price_cache: PriceCache) -> None:
        """Record opens for every ticker already priced in the cache.

        Called at startup once the market source has seeded the cache, so the seeded
        tickers' opens are fixed at boot rather than drifting to whenever the first
        HTTP request happens to land.
        """
        for ticker, update in price_cache.get_all().items():
            self.observe(ticker, update.price)

    def get(self, ticker: str) -> float | None:
        with self._lock:
            return self._opens.get(ticker)

    def clear(self) -> None:
        """Reset the registry. For tests, and for a clean process restart."""
        with self._lock:
            self._opens.clear()


# The process-wide instance. Tests call `open_prices.clear()` to isolate.
open_prices = OpenPriceRegistry()
