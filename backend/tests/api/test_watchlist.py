"""Tests for /api/watchlist routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.market import PriceCache
from tests.conftest import NEW_TICKER_PRICE, FakeMarketSource


class TestGetWatchlist:
    def test_returns_the_ten_seeded_tickers(self, client: TestClient) -> None:
        response = client.get("/api/watchlist")

        assert response.status_code == 200
        items = response.json()["watchlist"]
        assert len(items) == 10
        assert items[0]["ticker"] == "AAPL"

    def test_item_shape(self, client: TestClient, price_cache: PriceCache) -> None:
        price_cache.update("AAPL", 193.40)

        item = client.get("/api/watchlist").json()["watchlist"][0]

        assert set(item) == {
            "ticker",
            "price",
            "previous_price",
            "change",
            "change_percent",
            "direction",
            "open_price",
            "added_at",
        }
        assert item["price"] == 193.40
        assert item["previous_price"] == 190.00
        assert item["direction"] == "up"

    def test_price_fields_null_before_the_first_tick(
        self, client: TestClient, empty_cache: PriceCache
    ) -> None:
        from app.main import app

        app.state.price_cache = empty_cache

        item = client.get("/api/watchlist").json()["watchlist"][0]

        assert item["price"] is None
        assert item["direction"] is None


class TestAddTicker:
    def test_add_returns_201_and_the_item(
        self, client: TestClient, market_source: FakeMarketSource
    ) -> None:
        response = client.post("/api/watchlist", json={"ticker": "PYPL"})

        assert response.status_code == 201
        item = response.json()
        assert item["ticker"] == "PYPL"
        assert item["price"] == NEW_TICKER_PRICE
        assert set(item) == {
            "ticker",
            "price",
            "previous_price",
            "change",
            "change_percent",
            "direction",
            "open_price",
            "added_at",
        }
        assert market_source.added == ["PYPL"]

    def test_added_ticker_appears_in_the_watchlist(self, client: TestClient) -> None:
        client.post("/api/watchlist", json={"ticker": "pypl"})

        tickers = [i["ticker"] for i in client.get("/api/watchlist").json()["watchlist"]]

        assert tickers[-1] == "PYPL"
        assert len(tickers) == 11

    def test_duplicate_is_400(self, client: TestClient) -> None:
        response = client.post("/api/watchlist", json={"ticker": "AAPL"})

        assert response.status_code == 400
        assert response.json()["detail"] == "AAPL is already in your watchlist."

    @pytest.mark.parametrize("bad", ["123", "A B", "!!"])
    def test_malformed_ticker_is_400(self, client: TestClient, bad: str) -> None:
        response = client.post("/api/watchlist", json={"ticker": bad})

        assert response.status_code == 400
        assert "detail" in response.json()

    def test_empty_ticker_is_422(self, client: TestClient) -> None:
        assert client.post("/api/watchlist", json={"ticker": ""}).status_code == 422

    def test_missing_body_is_422(self, client: TestClient) -> None:
        assert client.post("/api/watchlist", json={}).status_code == 422


class TestRemoveTicker:
    def test_remove_returns_204(
        self, client: TestClient, market_source: FakeMarketSource
    ) -> None:
        response = client.delete("/api/watchlist/AAPL")

        assert response.status_code == 204
        assert response.content == b""
        assert market_source.removed == ["AAPL"]

    def test_removed_ticker_disappears_from_the_watchlist(self, client: TestClient) -> None:
        client.delete("/api/watchlist/AAPL")

        tickers = [i["ticker"] for i in client.get("/api/watchlist").json()["watchlist"]]

        assert "AAPL" not in tickers
        assert len(tickers) == 9

    def test_lowercase_path_ticker_works(self, client: TestClient) -> None:
        assert client.delete("/api/watchlist/aapl").status_code == 204

    def test_unknown_ticker_is_404(self, client: TestClient) -> None:
        response = client.delete("/api/watchlist/PYPL")

        assert response.status_code == 404
        assert response.json()["detail"] == "PYPL is not in your watchlist."

    def test_open_position_blocks_removal_with_400(self, client: TestClient) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 1})

        response = client.delete("/api/watchlist/AAPL")

        assert response.status_code == 400
        assert "open position" in response.json()["detail"]

    def test_removable_after_closing_the_position(self, client: TestClient) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 1})
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "sell", "quantity": 1})

        assert client.delete("/api/watchlist/AAPL").status_code == 204
