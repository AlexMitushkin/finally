"""Session-open prices: the registry, and the open_price field on watchlist items."""

from __future__ import annotations

import sqlite3

from app.market import PriceCache
from app.services.opens import OpenPriceRegistry, open_prices
from app.services.watchlist import add_ticker, get_watchlist, remove_ticker
from tests.conftest import NEW_TICKER_PRICE, TEST_PRICES, FakeMarketSource


class TestOpenPriceRegistry:
    def test_observe_records_first_price(self) -> None:
        registry = OpenPriceRegistry()
        assert registry.observe("AAPL", 190.0) == 190.0
        assert registry.get("AAPL") == 190.0

    def test_observe_never_overwrites(self) -> None:
        """The open is the *first* price seen, not the latest."""
        registry = OpenPriceRegistry()
        registry.observe("AAPL", 190.0)
        assert registry.observe("AAPL", 250.0) == 190.0
        assert registry.get("AAPL") == 190.0

    def test_get_unknown_ticker_is_none(self) -> None:
        assert OpenPriceRegistry().get("NOPE") is None

    def test_observe_none_price_records_nothing(self) -> None:
        """A ticker with no tick yet must not get an open of 0 or None."""
        registry = OpenPriceRegistry()
        assert registry.observe("AAPL", None) is None
        assert registry.get("AAPL") is None
        # A real price still lands afterwards.
        assert registry.observe("AAPL", 190.0) == 190.0

    def test_observe_cache_records_every_priced_ticker(self) -> None:
        registry = OpenPriceRegistry()
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        cache.update("TSLA", 250.0)

        registry.observe_cache(cache)

        assert registry.get("AAPL") == 190.0
        assert registry.get("TSLA") == 250.0

    def test_observe_cache_does_not_reanchor_later(self) -> None:
        """Calling observe_cache after prices have moved keeps the original opens."""
        registry = OpenPriceRegistry()
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        registry.observe_cache(cache)

        cache.update("AAPL", 205.0)
        registry.observe_cache(cache)

        assert registry.get("AAPL") == 190.0

    def test_clear(self) -> None:
        registry = OpenPriceRegistry()
        registry.observe("AAPL", 190.0)
        registry.clear()
        assert registry.get("AAPL") is None


class TestWatchlistOpenPrice:
    def test_get_watchlist_exposes_open_price(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        open_prices.observe_cache(price_cache)

        items = get_watchlist(db_conn, price_cache)

        assert items, "seeded watchlist should not be empty"
        for item in items:
            assert item["open_price"] == TEST_PRICES[item["ticker"]]

    def test_open_price_stays_fixed_as_price_moves(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        """This is the whole point: open is the denominator for the daily change."""
        open_prices.observe_cache(price_cache)
        price_cache.update("AAPL", 209.0)  # +10% on the day

        item = next(i for i in get_watchlist(db_conn, price_cache) if i["ticker"] == "AAPL")

        assert item["open_price"] == 190.00
        assert item["price"] == 209.0
        daily_change = (item["price"] - item["open_price"]) / item["open_price"] * 100
        assert daily_change == 10.0

    def test_open_price_is_none_before_first_tick(
        self, db_conn: sqlite3.Connection, empty_cache: PriceCache
    ) -> None:
        items = get_watchlist(db_conn, empty_cache)

        assert items
        assert all(item["open_price"] is None for item in items)
        assert all(item["price"] is None for item in items)

    def test_read_backfills_an_open_that_startup_missed(
        self, db_conn: sqlite3.Connection, empty_cache: PriceCache
    ) -> None:
        """A ticker whose first tick lands after startup still gets an open."""
        empty_cache.update("AAPL", 190.0)

        item = next(i for i in get_watchlist(db_conn, empty_cache) if i["ticker"] == "AAPL")

        assert item["open_price"] == 190.0

    async def test_added_ticker_gets_its_first_tick_as_open(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        item = await add_ticker(db_conn, price_cache, market_source, "PYPL")

        assert item["open_price"] == NEW_TICKER_PRICE
        assert open_prices.get("PYPL") == NEW_TICKER_PRICE

    async def test_open_survives_remove_and_readd(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        """Same session, same baseline: re-adding must not re-anchor the daily change."""
        open_prices.observe_cache(price_cache)
        assert open_prices.get("NFLX") == 600.00

        await remove_ticker(db_conn, price_cache, market_source, "NFLX")
        assert price_cache.get("NFLX") is None  # evicted from the cache

        # The source re-seeds it at a different price on re-add.
        item = await add_ticker(db_conn, price_cache, market_source, "NFLX")

        assert item["price"] == NEW_TICKER_PRICE
        assert item["open_price"] == 600.00, "re-adding must keep the original session open"
