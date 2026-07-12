"""Tests for GET /api/health."""

from __future__ import annotations

from fastapi.testclient import TestClient


class TestHealth:
    def test_returns_ok_with_market_source_and_ticker_count(self, client: TestClient) -> None:
        response = client.get("/api/health")

        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "market_source": "fakemarketsource",
            "tickers": 10,
        }

    def test_reports_the_simulator_when_it_is_active(self, client: TestClient) -> None:
        from app.main import app
        from app.market import PriceCache
        from app.market.simulator import SimulatorDataSource

        app.state.market_source = SimulatorDataSource(price_cache=PriceCache())

        body = client.get("/api/health").json()

        assert body["market_source"] == "simulator"
        assert body["tickers"] == 0  # not started

    def test_reports_none_when_no_source_is_wired(self, client: TestClient) -> None:
        from app.main import app

        app.state.market_source = None

        body = client.get("/api/health").json()

        assert body == {"status": "ok", "market_source": "none", "tickers": 0}
