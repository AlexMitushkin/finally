"""Mock mode: deterministic, offline, and able to parse the obvious intents.

The E2E suite drives the app with LLM_MOCK=true, so these phrasings are effectively
part of the contract with the DevOps agent.
"""

from __future__ import annotations

import sqlite3

import pytest

from app.llm.mock import DEFAULT_REPLY, generate_mock_response
from app.llm.prompt import ChatContext, build_context
from app.market import PriceCache
from app.services.portfolio import execute_trade


class TestDeterminism:
    def test_same_input_gives_byte_identical_output(self, context: ChatContext):
        first = generate_mock_response("buy 5 AAPL", context)
        second = generate_mock_response("buy 5 AAPL", context)
        assert first.model_dump() == second.model_dump()

    def test_repeated_portfolio_questions_are_stable(self, context: ChatContext):
        answers = {generate_mock_response("how is my portfolio?", context).message
                   for _ in range(5)}
        assert len(answers) == 1


class TestTradeIntent:
    @pytest.mark.parametrize(
        ("message", "side", "quantity", "ticker"),
        [
            ("buy 5 AAPL", "buy", 5.0, "AAPL"),
            ("Buy 5 shares of AAPL", "buy", 5.0, "AAPL"),
            ("buy 5 shares AAPL", "buy", 5.0, "AAPL"),
            ("please buy me 10 shares of nvidia", "buy", 10.0, "NVDA"),
            ("sell 2 TSLA", "sell", 2.0, "TSLA"),
            ("sell 2.5 shares of tesla now", "sell", 2.5, "TSLA"),
            ("purchase 3 MSFT", "buy", 3.0, "MSFT"),
            ("buy AAPL 7", "buy", 7.0, "AAPL"),
            ("I'd like to buy 1 share of apple", "buy", 1.0, "AAPL"),
            ("SELL 100 NFLX", "sell", 100.0, "NFLX"),
        ],
    )
    def test_parses_trade(self, context: ChatContext, message, side, quantity, ticker):
        response = generate_mock_response(message, context)
        assert len(response.trades) == 1
        trade = response.trades[0]
        assert (trade.side, trade.quantity, trade.ticker) == (side, quantity, ticker)

    def test_message_confirms_the_trade(self, context: ChatContext):
        response = generate_mock_response("buy 5 AAPL", context)
        assert "Buying 5 shares of AAPL" in response.message

    def test_singular_share_wording(self, context: ChatContext):
        assert "1 share of AAPL" in generate_mock_response("buy 1 AAPL", context).message

    def test_confirmation_context_is_phrased_as_pre_order_state(self, context: ChatContext):
        # The message is written before execution, so it must not claim the post-trade
        # book ("Buying 5 AAPL... you have no open positions" would contradict itself).
        message = generate_mock_response("buy 5 AAPL", context).message
        assert "Before this order" in message
        assert "no open positions yet" not in message

    def test_unknown_symbol_is_passed_through_for_the_validator_to_reject(
        self, context: ChatContext
    ):
        # The mock does not gatekeep symbols; execute_trade produces the real error.
        response = generate_mock_response("buy 5 ZZZZ", context)
        assert response.trades[0].ticker == "ZZZZ"

    @pytest.mark.parametrize(
        "message",
        ["how is my portfolio doing?", "hello", "what should I do?", "tell me about AAPL"],
    )
    def test_no_trade_without_an_intent(self, context: ChatContext, message):
        assert generate_mock_response(message, context).trades == []


class TestWatchlistIntent:
    @pytest.mark.parametrize(
        ("message", "ticker", "action"),
        [
            ("add NVDA to my watchlist", "NVDA", "add"),
            ("add PYPL to the watchlist", "PYPL", "add"),
            ("please add nvidia to my watchlist", "NVDA", "add"),
            ("remove JPM from my watchlist", "JPM", "remove"),
            ("drop NFLX from the watchlist", "NFLX", "remove"),
            ("watch PYPL", "PYPL", "add"),
            ("track SHOP for me", "SHOP", "add"),
            ("unwatch V", "V", "remove"),
        ],
    )
    def test_parses_watchlist_change(self, context: ChatContext, message, ticker, action):
        response = generate_mock_response(message, context)
        assert len(response.watchlist_changes) == 1
        change = response.watchlist_changes[0]
        assert (change.ticker, change.action) == (ticker, action)

    def test_message_confirms_the_change(self, context: ChatContext):
        response = generate_mock_response("add PYPL to my watchlist", context)
        assert "Adding PYPL to your watchlist" in response.message

    def test_add_without_watchlist_context_is_not_a_watchlist_change(self, context: ChatContext):
        # "add 5 AAPL" is not a watchlist edit; without the word watch/watchlist we stay out.
        assert generate_mock_response("add up my total value", context).watchlist_changes == []

    def test_a_trade_and_a_watchlist_change_in_one_message(self, context: ChatContext):
        response = generate_mock_response("buy 5 AAPL and add PYPL to my watchlist", context)
        assert response.trades[0].ticker == "AAPL"
        assert response.watchlist_changes[0].ticker == "PYPL"


class TestPortfolioAnswers:
    @pytest.mark.parametrize(
        "message",
        [
            "how is my portfolio doing?",
            "what's my cash balance?",
            "show me my positions",
            "what is my p&l?",
            "am I too concentrated?",
            "summarize my holdings",
        ],
    )
    def test_portfolio_questions_answer_with_real_numbers(self, context: ChatContext, message):
        response = generate_mock_response(message, context)
        assert "$10,000.00" in response.message
        assert response.trades == []
        assert response.watchlist_changes == []

    def test_summary_uses_live_positions(self, db_conn: sqlite3.Connection,
                                         price_cache: PriceCache):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 1900 of 10000
        price_cache.update("AAPL", 200.00)
        context = build_context(db_conn, price_cache)

        message = generate_mock_response("how is my portfolio?", context).message
        assert "AAPL" in message
        assert "1 position" in message
        assert "Largest position is AAPL" in message

    def test_concentration_is_called_out(self, db_conn: sqlite3.Connection,
                                         price_cache: PriceCache):
        execute_trade(db_conn, price_cache, "NVDA", "buy", 9)  # 7200 of 10000 = 72%
        context = build_context(db_conn, price_cache)
        assert "concentrated" in generate_mock_response("any risk?", context).message

    def test_watchlist_question(self, context: ChatContext):
        message = generate_mock_response("what am I watching?", context).message
        assert "AAPL" in message
        assert "10 tickers" in message


class TestFallback:
    @pytest.mark.parametrize("message", ["what is the weather?", "asdfgh", ""])
    def test_unrecognized_message_gets_the_default_reply(self, context: ChatContext, message):
        response = generate_mock_response(message, context)
        assert response.message == DEFAULT_REPLY
        assert response.trades == []

    def test_greeting(self, context: ChatContext):
        assert "Hello" in generate_mock_response("hi", context).message
