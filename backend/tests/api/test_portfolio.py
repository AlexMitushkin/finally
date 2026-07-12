"""Tests for /api/portfolio routes."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.market import PriceCache


class TestGetPortfolio:
    def test_fresh_portfolio_shape(self, client: TestClient) -> None:
        response = client.get("/api/portfolio")

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {
            "cash_balance",
            "positions",
            "positions_value",
            "total_value",
            "total_unrealized_pnl",
            "total_unrealized_pnl_percent",
            "starting_cash",
        }
        assert body["cash_balance"] == 10000.0
        assert body["total_value"] == 10000.0
        assert body["starting_cash"] == 10000.0
        assert body["positions"] == []

    def test_position_shape_after_a_trade(
        self, client: TestClient, price_cache: PriceCache
    ) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 10})
        price_cache.update("AAPL", 193.40)

        position = client.get("/api/portfolio").json()["positions"][0]

        assert set(position) == {
            "ticker",
            "quantity",
            "avg_cost",
            "current_price",
            "market_value",
            "unrealized_pnl",
            "unrealized_pnl_percent",
        }
        assert position["ticker"] == "AAPL"
        assert position["current_price"] == 193.40
        assert position["market_value"] == 1934.00

    def test_current_price_is_null_without_a_tick(
        self, client: TestClient, price_cache: PriceCache
    ) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 1})
        price_cache.remove("AAPL")

        position = client.get("/api/portfolio").json()["positions"][0]

        assert position["current_price"] is None
        assert position["market_value"] == 190.00
        assert position["unrealized_pnl"] == 0.0

    def test_503_when_the_price_cache_is_missing(self, client: TestClient) -> None:
        from app.main import app

        app.state.price_cache = None

        assert client.get("/api/portfolio").status_code == 503


class TestTrade:
    def test_buy_returns_trade_and_updated_portfolio(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 10}
        )

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"trade", "portfolio"}

        trade = body["trade"]
        assert set(trade) == {"id", "ticker", "side", "quantity", "price", "executed_at"}
        assert trade["ticker"] == "AAPL"
        assert trade["side"] == "buy"
        assert trade["quantity"] == 10
        assert trade["price"] == 190.00
        assert trade["executed_at"].endswith("Z")

        portfolio = body["portfolio"]
        assert portfolio["cash_balance"] == 8100.0
        assert portfolio["positions"][0]["quantity"] == 10

    def test_sell_returns_updated_portfolio(self, client: TestClient) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 10})

        response = client.post(
            "/api/portfolio/trade", json={"ticker": "AAPL", "side": "sell", "quantity": 10}
        )

        assert response.status_code == 200
        assert response.json()["portfolio"]["positions"] == []
        assert response.json()["portfolio"]["cash_balance"] == 10000.0

    def test_fractional_quantity(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "NVDA", "side": "buy", "quantity": 0.5}
        )

        assert response.status_code == 200
        assert response.json()["trade"]["quantity"] == 0.5

    def test_lowercase_ticker_is_normalized(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "aapl", "side": "buy", "quantity": 1}
        )

        assert response.json()["trade"]["ticker"] == "AAPL"

    def test_insufficient_cash_is_400_with_detail(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "NVDA", "side": "buy", "quantity": 100}
        )

        assert response.status_code == 400
        assert response.json() == {
            "detail": "Insufficient cash: need $80,000.00, have $10,000.00."
        }

    def test_insufficient_shares_is_400_with_detail(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "AAPL", "side": "sell", "quantity": 5}
        )

        assert response.status_code == 400
        assert response.json() == {
            "detail": "Insufficient shares: tried to sell 5 AAPL, hold 0."
        }

    def test_unknown_ticker_is_400(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "ZZZZ", "side": "buy", "quantity": 1}
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "Unknown ticker 'ZZZZ' — no price available."

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_is_400(self, client: TestClient, quantity: float) -> None:
        response = client.post(
            "/api/portfolio/trade",
            json={"ticker": "AAPL", "side": "buy", "quantity": quantity},
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "Quantity must be greater than zero."

    def test_invalid_side_is_400(self, client: TestClient) -> None:
        response = client.post(
            "/api/portfolio/trade", json={"ticker": "AAPL", "side": "hold", "quantity": 1}
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "Side must be 'buy' or 'sell'."

    def test_missing_field_is_422(self, client: TestClient) -> None:
        response = client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy"})

        assert response.status_code == 422

    def test_failed_trade_has_no_side_effects(self, client: TestClient) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "NVDA", "side": "buy", "quantity": 100})

        portfolio = client.get("/api/portfolio").json()
        assert portfolio["cash_balance"] == 10000.0
        assert portfolio["positions"] == []


class TestHistory:
    def test_empty_history(self, client: TestClient) -> None:
        response = client.get("/api/portfolio/history")

        assert response.status_code == 200
        assert response.json() == {"snapshots": []}

    def test_a_trade_produces_a_snapshot(self, client: TestClient) -> None:
        client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 1})

        snapshots = client.get("/api/portfolio/history").json()["snapshots"]

        assert len(snapshots) == 1
        assert set(snapshots[0]) == {"total_value", "recorded_at"}
        assert snapshots[0]["total_value"] == pytest.approx(10000.0)
        assert snapshots[0]["recorded_at"].endswith("Z")

    def test_limit_is_honoured(self, client: TestClient, db_conn: sqlite3.Connection) -> None:
        for i in range(5):
            db_conn.execute(
                "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
                "VALUES (?, 'default', ?, ?)",
                (f"s{i}", float(i), f"2026-07-0{i + 1}T00:00:00Z"),
            )
        db_conn.commit()

        snapshots = client.get("/api/portfolio/history?limit=2").json()["snapshots"]

        assert [s["total_value"] for s in snapshots] == [3.0, 4.0]

    @pytest.mark.parametrize("limit", [0, -1, 99999])
    def test_out_of_range_limit_is_422(self, client: TestClient, limit: int) -> None:
        assert client.get(f"/api/portfolio/history?limit={limit}").status_code == 422
