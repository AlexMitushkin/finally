"""Tests for the portfolio service: valuation, trade execution, snapshots."""

from __future__ import annotations

import sqlite3

import pytest

from app.market import PriceCache
from app.services.portfolio import (
    TradeError,
    execute_trade,
    get_history,
    get_portfolio,
    record_snapshot,
)


def _cash(conn: sqlite3.Connection) -> float:
    return conn.execute("SELECT cash_balance FROM users_profile WHERE id = 'default'").fetchone()[
        "cash_balance"
    ]


def _position(conn: sqlite3.Connection, ticker: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM positions WHERE user_id = 'default' AND ticker = ?", (ticker,)
    ).fetchone()


def _trades(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM trades ORDER BY rowid").fetchall()


def _snapshot_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM portfolio_snapshots").fetchone()["n"]


class TestGetPortfolio:
    def test_fresh_portfolio_is_all_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        portfolio = get_portfolio(db_conn, price_cache)

        assert portfolio["cash_balance"] == 10000.0
        assert portfolio["positions"] == []
        assert portfolio["positions_value"] == 0.0
        assert portfolio["total_value"] == 10000.0
        assert portfolio["total_unrealized_pnl"] == 0.0
        assert portfolio["total_unrealized_pnl_percent"] == 0.0
        assert portfolio["starting_cash"] == 10000.0

    def test_values_positions_at_the_cached_price(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 10 @ 190 = 1900
        price_cache.update("AAPL", 193.40)

        portfolio = get_portfolio(db_conn, price_cache)
        position = portfolio["positions"][0]

        assert position["ticker"] == "AAPL"
        assert position["quantity"] == 10
        assert position["avg_cost"] == 190.00
        assert position["current_price"] == 193.40
        assert position["market_value"] == 1934.00
        assert position["unrealized_pnl"] == 34.00
        assert position["unrealized_pnl_percent"] == pytest.approx(1.789, abs=0.001)

        assert portfolio["cash_balance"] == 8100.0
        assert portfolio["positions_value"] == 1934.00
        assert portfolio["total_value"] == 10034.00
        assert portfolio["total_unrealized_pnl"] == 34.00

    def test_position_without_a_price_falls_back_to_cost_basis(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        """current_price may be null; market_value/pnl must never be."""
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)
        price_cache.remove("AAPL")  # e.g. removed from the feed

        portfolio = get_portfolio(db_conn, price_cache)
        position = portfolio["positions"][0]

        assert position["current_price"] is None
        assert position["market_value"] == 1900.00  # cost basis
        assert position["unrealized_pnl"] == 0.0
        assert position["unrealized_pnl_percent"] == 0.0
        assert portfolio["total_value"] == 10000.0

    def test_total_pnl_percent_is_over_cost_basis(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # cost 1900
        execute_trade(db_conn, price_cache, "MSFT", "buy", 1)  # cost 420
        price_cache.update("AAPL", 209.00)  # +190 (10%)
        price_cache.update("MSFT", 420.00)  # flat

        portfolio = get_portfolio(db_conn, price_cache)

        assert portfolio["total_unrealized_pnl"] == 190.00
        # 190 / 2320 cost basis = 8.190%
        assert portfolio["total_unrealized_pnl_percent"] == pytest.approx(8.190, abs=0.001)

    def test_positions_sorted_by_ticker(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "MSFT", "buy", 1)
        execute_trade(db_conn, price_cache, "AAPL", "buy", 1)

        tickers = [p["ticker"] for p in get_portfolio(db_conn, price_cache)["positions"]]

        assert tickers == ["AAPL", "MSFT"]

    def test_missing_profile_is_created_with_starting_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        db_conn.execute("DELETE FROM users_profile")
        db_conn.commit()

        assert get_portfolio(db_conn, price_cache)["cash_balance"] == 10000.0


class TestBuy:
    def test_buy_debits_cash_and_creates_position(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        trade = execute_trade(db_conn, price_cache, "AAPL", "buy", 10)

        assert trade["ticker"] == "AAPL"
        assert trade["side"] == "buy"
        assert trade["quantity"] == 10
        assert trade["price"] == 190.00
        assert trade["executed_at"].endswith("Z")
        assert trade["id"]

        assert _cash(db_conn) == pytest.approx(8100.0)
        position = _position(db_conn, "AAPL")
        assert position["quantity"] == 10
        assert position["avg_cost"] == 190.00

    def test_buy_is_logged_as_a_trade(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        trade = execute_trade(db_conn, price_cache, "AAPL", "buy", 10)

        rows = _trades(db_conn)
        assert len(rows) == 1
        assert rows[0]["id"] == trade["id"]
        assert rows[0]["side"] == "buy"
        assert rows[0]["price"] == 190.00

    def test_buy_records_a_snapshot_immediately(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)

        assert _snapshot_count(db_conn) == 1
        assert get_history(db_conn)[0]["total_value"] == pytest.approx(10000.0)

    def test_weighted_average_cost_across_multiple_buys(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 10 @ 190 = 1900
        price_cache.update("AAPL", 210.00)
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 10 @ 210 = 2100

        position = _position(db_conn, "AAPL")
        assert position["quantity"] == 20
        assert position["avg_cost"] == pytest.approx(200.00)  # (1900 + 2100) / 20
        assert _cash(db_conn) == pytest.approx(6000.0)

    def test_weighted_average_cost_with_uneven_lots(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 3)  # 3 @ 190 = 570
        price_cache.update("AAPL", 200.00)
        execute_trade(db_conn, price_cache, "AAPL", "buy", 1)  # 1 @ 200 = 200

        position = _position(db_conn, "AAPL")
        assert position["quantity"] == 4
        assert position["avg_cost"] == pytest.approx(192.50)  # 770 / 4

    def test_fractional_buy(self, db_conn: sqlite3.Connection, price_cache: PriceCache) -> None:
        execute_trade(db_conn, price_cache, "NVDA", "buy", 0.5)  # 0.5 @ 800 = 400

        assert _position(db_conn, "NVDA")["quantity"] == 0.5
        assert _cash(db_conn) == pytest.approx(9600.0)

    def test_buy_with_exactly_all_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        price_cache.update("AAPL", 100.00)

        execute_trade(db_conn, price_cache, "AAPL", "buy", 100)  # 100 @ 100 = 10000

        assert _cash(db_conn) == pytest.approx(0.0, abs=1e-9)

    def test_insufficient_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "NVDA", "buy", 100)  # 100 @ 800 = 80,000

        assert str(exc.value) == "Insufficient cash: need $80,000.00, have $10,000.00."
        assert _position(db_conn, "NVDA") is None
        assert _cash(db_conn) == 10000.0
        assert _trades(db_conn) == []
        assert _snapshot_count(db_conn) == 0

    def test_ticker_is_normalized_to_uppercase(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        trade = execute_trade(db_conn, price_cache, " aapl ", "buy", 1)

        assert trade["ticker"] == "AAPL"
        assert _position(db_conn, "AAPL") is not None


class TestSell:
    @pytest.fixture(autouse=True)
    def _open_position(self, db_conn: sqlite3.Connection, price_cache: PriceCache) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 10 @ 190, cash 8100

    def test_partial_sell_reduces_quantity_and_credits_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        price_cache.update("AAPL", 200.00)

        trade = execute_trade(db_conn, price_cache, "AAPL", "sell", 4)  # 4 @ 200 = 800

        assert trade["side"] == "sell"
        assert trade["price"] == 200.00
        position = _position(db_conn, "AAPL")
        assert position["quantity"] == 6
        assert position["avg_cost"] == 190.00  # unchanged by a sell
        assert _cash(db_conn) == pytest.approx(8900.0)

    def test_full_sell_deletes_the_position(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        price_cache.update("AAPL", 200.00)

        execute_trade(db_conn, price_cache, "AAPL", "sell", 10)

        assert _position(db_conn, "AAPL") is None
        assert _cash(db_conn) == pytest.approx(10100.0)
        assert get_portfolio(db_conn, price_cache)["positions"] == []

    def test_sell_at_a_loss(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        price_cache.update("AAPL", 150.00)

        execute_trade(db_conn, price_cache, "AAPL", "sell", 10)  # 10 @ 150 = 1500

        assert _cash(db_conn) == pytest.approx(9600.0)  # lost 400
        assert _position(db_conn, "AAPL") is None

    def test_fractional_sell_leaves_a_fractional_position(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "sell", 0.25)

        assert _position(db_conn, "AAPL")["quantity"] == pytest.approx(9.75)

    def test_selling_back_fractional_lots_closes_the_position(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        """Float dust must not leave a phantom position behind (epsilon cleanup)."""
        execute_trade(db_conn, price_cache, "AAPL", "buy", 0.1)
        execute_trade(db_conn, price_cache, "AAPL", "buy", 0.2)  # 10.3 total, inexact in binary

        execute_trade(db_conn, price_cache, "AAPL", "sell", 10.3)

        assert _position(db_conn, "AAPL") is None

    def test_insufficient_shares(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "AAPL", "sell", 11)

        assert str(exc.value) == "Insufficient shares: tried to sell 11 AAPL, hold 10."
        assert _position(db_conn, "AAPL")["quantity"] == 10

    def test_sell_with_no_position_at_all(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "TSLA", "sell", 3)

        assert str(exc.value) == "Insufficient shares: tried to sell 3 TSLA, hold 0."

    def test_sell_records_a_snapshot(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        before = _snapshot_count(db_conn)

        execute_trade(db_conn, price_cache, "AAPL", "sell", 1)

        assert _snapshot_count(db_conn) == before + 1


class TestTradeValidation:
    @pytest.mark.parametrize("quantity", [0, -1, -0.5])
    def test_zero_or_negative_quantity(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache, quantity: float
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "AAPL", "buy", quantity)

        assert str(exc.value) == "Quantity must be greater than zero."

    @pytest.mark.parametrize("quantity", [float("nan"), float("inf")])
    def test_non_finite_quantity(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache, quantity: float
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "AAPL", "buy", quantity)

        assert str(exc.value) == "Quantity must be greater than zero."

    def test_unknown_ticker(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "ZZZZ", "buy", 1)

        assert str(exc.value) == "Unknown ticker 'ZZZZ' — no price available."

    def test_ticker_with_no_price_yet(
        self, db_conn: sqlite3.Connection, empty_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, empty_cache, "AAPL", "buy", 1)

        assert str(exc.value) == "Unknown ticker 'AAPL' — no price available."

    @pytest.mark.parametrize("side", ["hold", "", "BUYY"])
    def test_invalid_side(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache, side: str
    ) -> None:
        with pytest.raises(TradeError) as exc:
            execute_trade(db_conn, price_cache, "AAPL", side, 1)

        assert str(exc.value) == "Side must be 'buy' or 'sell'."

    @pytest.mark.parametrize("side", ["BUY", "Buy", " buy "])
    def test_side_is_case_and_whitespace_insensitive(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache, side: str
    ) -> None:
        trade = execute_trade(db_conn, price_cache, "AAPL", side, 1)

        assert trade["side"] == "buy"

    def test_failed_trade_leaves_no_side_effects(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        with pytest.raises(TradeError):
            execute_trade(db_conn, price_cache, "AAPL", "buy", 1000)

        assert _cash(db_conn) == 10000.0
        assert _trades(db_conn) == []
        assert _snapshot_count(db_conn) == 0


class TestSnapshotsAndHistory:
    def test_record_snapshot_captures_total_value(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # cash 8100, 10 @ 190
        price_cache.update("AAPL", 200.00)  # position now worth 2000

        record_snapshot(db_conn, price_cache)

        assert get_history(db_conn)[-1]["total_value"] == pytest.approx(10100.0)

    def test_snapshot_of_an_all_cash_portfolio(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ) -> None:
        record_snapshot(db_conn, price_cache)

        history = get_history(db_conn)
        assert len(history) == 1
        assert history[0]["total_value"] == 10000.0
        assert history[0]["recorded_at"].endswith("Z")

    def test_history_is_empty_before_any_snapshot(self, db_conn: sqlite3.Connection) -> None:
        assert get_history(db_conn) == []

    def test_history_is_oldest_first(self, db_conn: sqlite3.Connection) -> None:
        for i, value in enumerate([100.0, 200.0, 300.0]):
            db_conn.execute(
                "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
                "VALUES (?, 'default', ?, ?)",
                (f"s{i}", value, f"2026-07-1{i}T00:00:00Z"),
            )
        db_conn.commit()

        history = get_history(db_conn)

        assert [h["total_value"] for h in history] == [100.0, 200.0, 300.0]
        assert history[0]["recorded_at"] < history[-1]["recorded_at"]

    def test_limit_returns_the_most_recent_snapshots_oldest_first(
        self, db_conn: sqlite3.Connection
    ) -> None:
        for i in range(10):
            db_conn.execute(
                "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
                "VALUES (?, 'default', ?, ?)",
                (f"s{i}", float(i), f"2026-07-{i + 1:02d}T00:00:00Z"),
            )
        db_conn.commit()

        history = get_history(db_conn, limit=3)

        assert [h["total_value"] for h in history] == [7.0, 8.0, 9.0]

    def test_history_is_scoped_to_the_user(self, db_conn: sqlite3.Connection) -> None:
        db_conn.execute(
            "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
            "VALUES ('other', 'someone-else', 999.0, '2026-07-12T00:00:00Z')"
        )
        db_conn.commit()

        assert get_history(db_conn) == []
