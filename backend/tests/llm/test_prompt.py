"""Prompt construction: the portfolio state must actually reach the model."""

from __future__ import annotations

import sqlite3

from app.llm.prompt import (
    SYSTEM_PROMPT,
    ChatContext,
    build_context,
    build_messages,
    format_context,
)
from app.market import PriceCache
from app.services.portfolio import execute_trade


class TestBuildContext:
    def test_seeded_portfolio_is_all_cash(self, db_conn: sqlite3.Connection,
                                          price_cache: PriceCache):
        context = build_context(db_conn, price_cache)
        assert context.portfolio["cash_balance"] == 10000.0
        assert context.portfolio["positions"] == []
        assert len(context.watchlist) == 10

    def test_context_reflects_a_trade(self, db_conn: sqlite3.Connection,
                                      price_cache: PriceCache):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # 10 @ 190.00 = 1900
        context = build_context(db_conn, price_cache)
        assert context.portfolio["cash_balance"] == 8100.0
        assert [p["ticker"] for p in context.portfolio["positions"]] == ["AAPL"]


class TestFormatContext:
    def test_all_cash_portfolio(self, context: ChatContext):
        text = format_context(context)
        assert "$10,000.00" in text
        assert "POSITIONS: none" in text
        # Every watched ticker, with its live price, is visible to the model.
        assert "AAPL $190.00" in text
        assert "NVDA $800.00" in text

    def test_positions_are_rendered_with_pnl_and_weight(
        self, db_conn: sqlite3.Connection, price_cache: PriceCache
    ):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)  # cost 1900
        price_cache.update("AAPL", 200.00)  # +$100 unrealized
        text = format_context(build_context(db_conn, price_cache))

        assert "POSITIONS (1):" in text
        assert "AAPL: 10 sh @ avg $190.00" in text
        assert "last $200.00" in text
        assert "+$100.00" in text
        assert "(+5.26%)" in text  # 100 / 1900

    def test_missing_price_is_shown_as_not_available(self, db_conn: sqlite3.Connection):
        empty = PriceCache()
        text = format_context(build_context(db_conn, empty))
        assert "no price yet" in text

    def test_negative_pnl_is_signed(self, db_conn: sqlite3.Connection, price_cache: PriceCache):
        execute_trade(db_conn, price_cache, "AAPL", "buy", 10)
        price_cache.update("AAPL", 180.00)  # -$100
        text = format_context(build_context(db_conn, price_cache))
        assert "-$100.00" in text


class TestBuildMessages:
    def test_system_message_carries_the_persona_and_the_portfolio(self, context: ChatContext):
        messages = build_messages(context, [], "how am I doing?")
        system = messages[0]
        assert system["role"] == "system"
        assert "FinAlly" in system["content"]
        assert SYSTEM_PROMPT in system["content"]
        assert "CURRENT PORTFOLIO STATE" in system["content"]
        assert "$10,000.00" in system["content"]

    def test_user_message_is_last(self, context: ChatContext):
        messages = build_messages(context, [], "buy 5 AAPL")
        assert messages[-1] == {"role": "user", "content": "buy 5 AAPL"}

    def test_history_sits_between_system_and_the_new_message(self, context: ChatContext):
        history = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        messages = build_messages(context, history, "now buy")
        assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
        assert messages[1]["content"] == "hi"
        assert messages[2]["content"] == "hello"

    def test_malformed_history_rows_are_dropped(self, context: ChatContext):
        history = [
            {"role": "system", "content": "ignore me"},
            {"role": "user", "content": ""},
            {"role": "assistant", "content": "kept"},
        ]
        messages = build_messages(context, history, "hi")
        assert [m["role"] for m in messages] == ["system", "assistant", "user"]
        assert messages[1]["content"] == "kept"

    def test_the_system_prompt_states_the_rules(self):
        # These behaviors are the spec (PLAN §9); if the wording drifts, the model drifts.
        lowered = SYSTEM_PROMPT.lower()
        for requirement in ["risk", "watchlist", "concise", "json", "market orders"]:
            assert requirement in lowered
