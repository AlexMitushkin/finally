"""Auto-execution: the model's actions run through the same validators as manual ones."""

from __future__ import annotations

import sqlite3

import pytest

from app.llm.executor import append_failure_notes, collect_errors, execute_actions
from app.llm.schema import LLMResponse, TradeAction, WatchlistChange
from app.market import PriceCache
from app.services.portfolio import execute_trade, get_portfolio
from tests.conftest import FakeMarketSource


def response(trades=None, changes=None) -> LLMResponse:
    return LLMResponse(
        message="m",
        trades=trades or [],
        watchlist_changes=changes or [],
    )


def trade(ticker="AAPL", side="buy", quantity=1.0) -> TradeAction:
    return TradeAction(ticker=ticker, side=side, quantity=quantity)


class TestTradeExecution:
    async def test_buy_executes_and_moves_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("AAPL", "buy", 10)])
        )

        assert actions["trades"] == [
            {
                "ticker": "AAPL",
                "side": "buy",
                "quantity": 10.0,
                "status": "executed",
                "price": 190.0,
                "error": None,
            }
        ]
        portfolio = get_portfolio(db_conn, price_cache)
        assert portfolio["cash_balance"] == 8100.0  # 10000 - 10*190
        assert portfolio["positions"][0]["ticker"] == "AAPL"

    async def test_sell_executes(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)

        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("AAPL", "sell", 4)])
        )

        assert actions["trades"][0]["status"] == "executed"
        assert get_portfolio(db_conn, price_cache)["positions"][0]["quantity"] == 6.0

    async def test_fractional_and_lowercase_ticker(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("aapl", "BUY", 2.5)])
        )
        assert actions["trades"][0]["ticker"] == "AAPL"
        assert actions["trades"][0]["status"] == "executed"

    async def test_multiple_trades_execute_in_order(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn,
            price_cache,
            market_source,
            response(trades=[trade("AAPL", "buy", 1), trade("MSFT", "buy", 2)]),
        )
        assert [t["ticker"] for t in actions["trades"]] == ["AAPL", "MSFT"]
        assert all(t["status"] == "executed" for t in actions["trades"])

    async def test_no_actions_returns_both_keys_empty(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(db_conn, price_cache, market_source, response())
        assert actions == {"trades": [], "watchlist_changes": []}


class TestTradeFailures:
    async def test_insufficient_cash(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        # 100 NVDA @ 800 = 80,000 against 10,000 of cash.
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("NVDA", "buy", 100)])
        )

        result = actions["trades"][0]
        assert result["status"] == "failed"
        assert result["price"] is None
        assert result["error"] == "Insufficient cash: need $80,000.00, have $10,000.00."
        assert get_portfolio(db_conn, price_cache)["cash_balance"] == 10000.0  # untouched

    async def test_insufficient_shares(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("AAPL", "sell", 10)])
        )
        assert actions["trades"][0]["status"] == "failed"
        assert "Insufficient shares" in actions["trades"][0]["error"]

    async def test_unknown_ticker(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("ZZZZ", "buy", 1)])
        )
        assert actions["trades"][0]["error"] == "Unknown ticker 'ZZZZ' — no price available."

    @pytest.mark.parametrize("quantity", [-5.0, 0.0])
    async def test_bad_quantity_is_rejected_by_the_real_validator(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource, quantity: float
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(trades=[trade("AAPL", "buy", quantity)]),
        )
        result = actions["trades"][0]
        assert result["status"] == "failed"
        assert result["error"] == "Quantity must be greater than zero."

    async def test_hallucinated_side(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source, response(trades=[trade("AAPL", "short", 1)])
        )
        assert actions["trades"][0]["status"] == "failed"
        assert actions["trades"][0]["error"] == "Side must be 'buy' or 'sell'."

    async def test_a_failed_trade_does_not_block_the_next_one(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn,
            price_cache,
            market_source,
            response(trades=[trade("NVDA", "buy", 100), trade("AAPL", "buy", 1)]),
        )
        assert actions["trades"][0]["status"] == "failed"
        assert actions["trades"][1]["status"] == "executed"


class TestWatchlistExecution:
    async def test_add(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="PYPL", action="add")]),
        )

        assert actions["watchlist_changes"] == [
            {"ticker": "PYPL", "action": "add", "status": "executed", "error": None}
        ]
        # The data source was told to start streaming it.
        assert "PYPL" in market_source.added
        row = db_conn.execute(
            "SELECT ticker FROM watchlist WHERE ticker = 'PYPL'"
        ).fetchone()
        assert row is not None

    async def test_remove(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="NFLX", action="remove")]),
        )

        assert actions["watchlist_changes"][0]["status"] == "executed"
        assert "NFLX" in market_source.removed
        assert db_conn.execute(
            "SELECT ticker FROM watchlist WHERE ticker = 'NFLX'"
        ).fetchone() is None

    async def test_duplicate_add_fails_gracefully(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="AAPL", action="add")]),
        )
        result = actions["watchlist_changes"][0]
        assert result["status"] == "failed"
        assert result["error"] == "AAPL is already in your watchlist."

    async def test_removing_a_held_ticker_fails_gracefully(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 1)

        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="AAPL", action="remove")]),
        )
        result = actions["watchlist_changes"][0]
        assert result["status"] == "failed"
        assert "open position" in result["error"]

    async def test_removing_an_unwatched_ticker_fails_gracefully(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="PYPL", action="remove")]),
        )
        assert actions["watchlist_changes"][0]["error"] == "PYPL is not in your watchlist."

    async def test_unknown_action_verb_is_reported_not_guessed(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="PYPL", action="star")]),
        )
        result = actions["watchlist_changes"][0]
        assert result["status"] == "failed"
        assert result["error"] == "Unknown watchlist action 'star'. Expected 'add' or 'remove'."
        assert "PYPL" not in market_source.added

    @pytest.mark.parametrize(("verb", "normalized"), [("watch", "add"), ("track", "add"),
                                                      ("delete", "remove"), ("drop", "remove")])
    async def test_near_miss_verbs_are_tolerated(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource, verb: str, normalized: str
    ):
        ticker = "PYPL" if normalized == "add" else "NFLX"
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker=ticker, action=verb)]),
        )
        result = actions["watchlist_changes"][0]
        assert result["status"] == "executed"
        assert result["action"] == normalized  # echoed normalized, per CONTRACTS §5

    async def test_invalid_ticker_fails_gracefully(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn, price_cache, market_source,
            response(changes=[WatchlistChange(ticker="", action="add")]),
        )
        assert actions["watchlist_changes"][0]["status"] == "failed"


class TestCombinedAndReporting:
    async def test_trades_and_watchlist_changes_together(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache,
        market_source: FakeMarketSource
    ):
        actions = await execute_actions(
            db_conn,
            price_cache,
            market_source,
            response(
                trades=[trade("AAPL", "buy", 1)],
                changes=[WatchlistChange(ticker="PYPL", action="add")],
            ),
        )
        assert actions["trades"][0]["status"] == "executed"
        assert actions["watchlist_changes"][0]["status"] == "executed"

    def test_collect_errors_gathers_every_failure(self):
        actions = {
            "trades": [
                {"status": "failed", "error": "Insufficient cash."},
                {"status": "executed", "error": None},
            ],
            "watchlist_changes": [{"status": "failed", "error": "Already watching."}],
        }
        assert collect_errors(actions) == ["Insufficient cash.", "Already watching."]

    def test_append_failure_notes_is_a_noop_when_everything_worked(self):
        actions = {"trades": [{"status": "executed", "error": None}], "watchlist_changes": []}
        assert append_failure_notes("All good.", actions) == "All good."

    def test_append_failure_notes_makes_the_message_honest(self):
        # The model wrote its message before we executed; the truth gets appended.
        actions = {
            "trades": [{"status": "failed", "error": "Insufficient cash: need $80,000.00."}],
            "watchlist_changes": [],
        }
        message = append_failure_notes("Bought 100 NVDA for you!", actions)
        assert message.startswith("Bought 100 NVDA for you!")
        assert "Insufficient cash: need $80,000.00." in message
