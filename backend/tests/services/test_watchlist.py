"""Tests for the watchlist service (including market data source syncing)."""

from __future__ import annotations

import sqlite3

import pytest

from app.market import PriceCache
from app.services.portfolio import execute_trade
from app.services.watchlist import WatchlistError, add_ticker, get_watchlist, remove_ticker
from tests.conftest import NEW_TICKER_PRICE, FakeMarketSource


def _tickers(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT ticker FROM watchlist ORDER BY added_at, rowid").fetchall()
    return [row["ticker"] for row in rows]


class TestGetWatchlist:
    def test_returns_the_seeded_tickers_in_order(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        items = get_watchlist(db_conn, price_cache)

        assert [item["ticker"] for item in items] == [
            "AAPL",
            "GOOGL",
            "MSFT",
            "AMZN",
            "TSLA",
            "NVDA",
            "META",
            "JPM",
            "V",
            "NFLX",
        ]

    def test_item_carries_live_price_fields(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        price_cache.update("AAPL", 193.40)  # previous was 190.00

        item = next(i for i in get_watchlist(db_conn, price_cache) if i["ticker"] == "AAPL")

        assert item["price"] == 193.40
        assert item["previous_price"] == 190.00
        assert item["change"] == pytest.approx(3.40)
        assert item["change_percent"] == pytest.approx(1.7895, abs=0.001)
        assert item["direction"] == "up"
        assert item["added_at"].endswith("Z")

    def test_direction_down(self, db_conn: sqlite3.Connection, price_cache: PriceCache) -> None:
        price_cache.update("AAPL", 180.00)

        item = next(i for i in get_watchlist(db_conn, price_cache) if i["ticker"] == "AAPL")

        assert item["direction"] == "down"
        assert item["change"] == pytest.approx(-10.0)

    def test_price_fields_are_null_before_the_first_tick(
        self, db_conn: sqlite3.Connection, empty_cache: PriceCache
    ) -> None:
        items = get_watchlist(db_conn, empty_cache)

        assert len(items) == 10
        for item in items:
            assert item["price"] is None
            assert item["previous_price"] is None
            assert item["change"] is None
            assert item["change_percent"] is None
            assert item["direction"] is None
            assert item["added_at"].endswith("Z")

    def test_empty_watchlist(self, db_conn: sqlite3.Connection, price_cache: PriceCache) -> None:
        db_conn.execute("DELETE FROM watchlist")
        db_conn.commit()

        assert get_watchlist(db_conn, price_cache) == []


class TestAddTicker:
    async def test_adds_row_and_registers_with_the_data_source(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        item = await add_ticker(db_conn, price_cache, market_source, "PYPL")

        assert item["ticker"] == "PYPL"
        assert item["price"] == NEW_TICKER_PRICE
        assert item["added_at"].endswith("Z")
        assert "PYPL" in _tickers(db_conn)
        assert market_source.added == ["PYPL"]
        assert "PYPL" in market_source.get_tickers()

    async def test_uppercases_and_strips_the_ticker(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        item = await add_ticker(db_conn, price_cache, market_source, "  pypl  ")

        assert item["ticker"] == "PYPL"
        assert market_source.added == ["PYPL"]

    async def test_duplicate_is_rejected(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        with pytest.raises(WatchlistError) as exc:
            await add_ticker(db_conn, price_cache, market_source, "aapl")

        assert str(exc.value) == "AAPL is already in your watchlist."
        assert exc.value.not_found is False
        assert len(_tickers(db_conn)) == 10
        assert market_source.added == []  # the data source was not touched

    @pytest.mark.parametrize("bad", ["", "   ", "123", "TOOLONGTICKER", "A B", "AA$"])
    async def test_malformed_ticker_is_rejected(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
        bad: str,
    ) -> None:
        with pytest.raises(WatchlistError):
            await add_ticker(db_conn, price_cache, market_source, bad)

        assert len(_tickers(db_conn)) == 10
        assert market_source.added == []

    async def test_price_is_null_when_the_source_has_not_ticked_yet(
        self, db_conn: sqlite3.Connection, empty_cache: PriceCache
    ) -> None:
        """A source that prices only on its next poll (e.g. Massive) yields null fields."""

        class SilentSource(FakeMarketSource):
            async def add_ticker(self, ticker: str) -> None:
                self.added.append(ticker)  # registers, but no price yet

        item = await add_ticker(db_conn, empty_cache, SilentSource(empty_cache), "PYPL")

        assert item["ticker"] == "PYPL"
        assert item["price"] is None
        assert item["direction"] is None
        assert "PYPL" in _tickers(db_conn)


class TestRemoveTicker:
    async def test_removes_row_and_unregisters_from_the_data_source(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        await remove_ticker(db_conn, price_cache, market_source, "AAPL")

        assert "AAPL" not in _tickers(db_conn)
        assert len(_tickers(db_conn)) == 9
        assert market_source.removed == ["AAPL"]
        assert "AAPL" not in market_source.get_tickers()
        assert price_cache.get("AAPL") is None  # evicted from the cache

    async def test_is_case_insensitive(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        await remove_ticker(db_conn, price_cache, market_source, "aapl")

        assert "AAPL" not in _tickers(db_conn)

    async def test_missing_ticker_raises_not_found(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        with pytest.raises(WatchlistError) as exc:
            await remove_ticker(db_conn, price_cache, market_source, "PYPL")

        assert exc.value.not_found is True
        assert str(exc.value) == "PYPL is not in your watchlist."
        assert market_source.removed == []

    async def test_open_position_blocks_removal(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 1)

        with pytest.raises(WatchlistError) as exc:
            await remove_ticker(db_conn, price_cache, market_source, "AAPL")

        assert exc.value.not_found is False
        assert "open position" in str(exc.value)
        assert "AAPL" in _tickers(db_conn)
        assert market_source.removed == []
        assert price_cache.get("AAPL") is not None  # price feed intact

    async def test_removable_once_the_position_is_closed(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 1)
        execute_trade(db_conn, price_cache, "AAPL", "sell", 1)

        await remove_ticker(db_conn, price_cache, market_source, "AAPL")

        assert "AAPL" not in _tickers(db_conn)


class TestRoundTrip:
    async def test_add_then_remove(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        await add_ticker(db_conn, price_cache, market_source, "PYPL")
        await remove_ticker(db_conn, price_cache, market_source, "PYPL")

        assert _tickers(db_conn) == [
            "AAPL",
            "GOOGL",
            "MSFT",
            "AMZN",
            "TSLA",
            "NVDA",
            "META",
            "JPM",
            "V",
            "NFLX",
        ]
        assert market_source.added == ["PYPL"]
        assert market_source.removed == ["PYPL"]

    async def test_re_adding_after_removal_is_allowed(
        self,
        db_conn: sqlite3.Connection,
        price_cache: PriceCache,
        market_source: FakeMarketSource,
    ) -> None:
        await remove_ticker(db_conn, price_cache, market_source, "AAPL")
        item = await add_ticker(db_conn, price_cache, market_source, "AAPL")

        assert item["ticker"] == "AAPL"
        assert "AAPL" in _tickers(db_conn)
