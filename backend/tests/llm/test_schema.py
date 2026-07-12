"""Structured-output parsing: every valid shape, and every way a model can misbehave.

The governing rule: parse_response NEVER raises. Bad content degrades into a
sensible message and/or an action that the real validators will reject later.
"""

from __future__ import annotations

import json

import pytest

from app.llm.schema import (
    ACTIONS_ONLY_MESSAGE,
    EMPTY_RESPONSE_MESSAGE,
    MAX_ACTIONS,
    LLMResponse,
    parse_response,
)


class TestValidShapes:
    def test_message_only(self):
        result = parse_response(json.dumps({"message": "Your book is all cash."}))
        assert result.message == "Your book is all cash."
        assert result.trades == []
        assert result.watchlist_changes == []
        assert result.has_actions is False

    def test_message_with_trade(self):
        result = parse_response(
            json.dumps(
                {
                    "message": "Buying now.",
                    "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 10}],
                }
            )
        )
        assert result.message == "Buying now."
        assert len(result.trades) == 1
        trade = result.trades[0]
        assert (trade.ticker, trade.side, trade.quantity) == ("AAPL", "buy", 10.0)
        assert result.has_actions is True

    def test_message_with_watchlist_change(self):
        result = parse_response(
            json.dumps(
                {
                    "message": "Tracking it.",
                    "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
                }
            )
        )
        change = result.watchlist_changes[0]
        assert (change.ticker, change.action) == ("PYPL", "add")

    def test_all_fields_together(self):
        result = parse_response(
            json.dumps(
                {
                    "message": "Rebalancing.",
                    "trades": [
                        {"ticker": "AAPL", "side": "buy", "quantity": 5},
                        {"ticker": "TSLA", "side": "sell", "quantity": 2.5},
                    ],
                    "watchlist_changes": [
                        {"ticker": "PYPL", "action": "add"},
                        {"ticker": "NFLX", "action": "remove"},
                    ],
                }
            )
        )
        assert [t.ticker for t in result.trades] == ["AAPL", "TSLA"]
        assert result.trades[1].quantity == 2.5
        assert [c.action for c in result.watchlist_changes] == ["add", "remove"]

    def test_explicit_empty_arrays(self):
        result = parse_response(
            json.dumps({"message": "Nothing to do.", "trades": [], "watchlist_changes": []})
        )
        assert result.has_actions is False

    def test_null_arrays_are_treated_as_empty(self):
        result = parse_response(
            json.dumps({"message": "Nope.", "trades": None, "watchlist_changes": None})
        )
        assert result.trades == []
        assert result.watchlist_changes == []

    def test_ticker_and_side_are_normalized(self):
        result = parse_response(
            json.dumps({"message": "x", "trades": [{"ticker": " aapl ", "side": "BUY", "q": 1,
                                                    "quantity": 3}]})
        )
        assert result.trades[0].ticker == "AAPL"
        assert result.trades[0].side == "buy"

    def test_quantity_as_numeric_string_is_coerced(self):
        result = parse_response(
            json.dumps({"message": "x", "trades": [{"ticker": "AAPL", "side": "buy",
                                                    "quantity": "7"}]})
        )
        assert result.trades[0].quantity == 7.0


class TestWrappedJson:
    def test_code_fenced_json(self):
        raw = '```json\n{"message": "Fenced."}\n```'
        assert parse_response(raw).message == "Fenced."

    def test_bare_code_fence(self):
        raw = '```\n{"message": "Fenced."}\n```'
        assert parse_response(raw).message == "Fenced."

    def test_json_surrounded_by_prose(self):
        raw = 'Sure! Here you go:\n{"message": "Embedded.", "trades": []}\nHope that helps.'
        assert parse_response(raw).message == "Embedded."


class TestMalformedOutput:
    def test_unparseable_json_falls_back_to_the_raw_text(self):
        # The model ignored the schema and just talked — show the user what it said.
        result = parse_response("I think you should diversify.")
        assert result.message == "I think you should diversify."
        assert result.has_actions is False

    def test_truncated_json_does_not_raise(self):
        result = parse_response('{"message": "cut off in the mid')
        assert isinstance(result, LLMResponse)
        assert result.message  # something user-visible, whatever it is
        assert result.has_actions is False

    @pytest.mark.parametrize("raw", [None, "", "   ", "\n\t "])
    def test_empty_content_yields_the_fallback_message(self, raw):
        result = parse_response(raw)
        assert result.message == EMPTY_RESPONSE_MESSAGE
        assert result.has_actions is False

    def test_missing_message_with_actions_gets_a_default_message(self):
        result = parse_response(
            json.dumps({"trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1}]})
        )
        assert result.message == ACTIONS_ONLY_MESSAGE
        assert len(result.trades) == 1

    def test_missing_message_without_actions_gets_the_fallback(self):
        assert parse_response(json.dumps({"trades": []})).message == EMPTY_RESPONSE_MESSAGE

    def test_non_string_message_is_coerced(self):
        assert parse_response(json.dumps({"message": 42})).message == "42"

    def test_message_of_wrong_type_falls_back(self):
        assert parse_response(json.dumps({"message": {"text": "hi"}})).message == (
            EMPTY_RESPONSE_MESSAGE
        )

    def test_json_array_instead_of_object(self):
        result = parse_response(json.dumps([{"message": "hi"}]))
        assert isinstance(result, LLMResponse)
        assert result.has_actions is False

    def test_hallucinated_fields_are_ignored(self):
        result = parse_response(
            json.dumps(
                {
                    "message": "Done.",
                    "confidence": 0.97,
                    "reasoning": "because",
                    "trades": [
                        {"ticker": "AAPL", "side": "buy", "quantity": 1, "limit_price": 180.0}
                    ],
                }
            )
        )
        assert result.message == "Done."
        assert result.trades[0].ticker == "AAPL"
        assert not hasattr(result.trades[0], "limit_price")

    def test_negative_quantity_survives_parsing(self):
        # Deliberate: execute_trade must be the one to reject it, so the user gets
        # the canonical "Quantity must be greater than zero." message.
        result = parse_response(
            json.dumps({"message": "x", "trades": [{"ticker": "AAPL", "side": "buy",
                                                    "quantity": -5}]})
        )
        assert result.trades[0].quantity == -5.0

    def test_unknown_side_survives_parsing(self):
        result = parse_response(
            json.dumps({"message": "x", "trades": [{"ticker": "AAPL", "side": "short",
                                                    "quantity": 5}]})
        )
        assert result.trades[0].side == "short"

    def test_unknown_watchlist_verb_survives_parsing(self):
        result = parse_response(
            json.dumps({"message": "x", "watchlist_changes": [{"ticker": "AAPL",
                                                               "action": "star"}]})
        )
        assert result.watchlist_changes[0].action == "star"

    @pytest.mark.parametrize("quantity", ["five", None, True, [1], {"n": 1}, float("nan"),
                                          float("inf")])
    def test_unusable_quantity_becomes_zero(self, quantity):
        # 0.0 is rejected downstream by the same validator a manual trade hits.
        raw = json.dumps(
            {"message": "x", "trades": [{"ticker": "AAPL", "side": "buy", "quantity": quantity}]},
            default=str,
        )
        result = parse_response(raw)
        assert result.trades[0].quantity == 0.0

    def test_missing_trade_fields_become_empty_strings(self):
        result = parse_response(json.dumps({"message": "x", "trades": [{}]}))
        trade = result.trades[0]
        assert (trade.ticker, trade.side, trade.quantity) == ("", "", 0.0)

    def test_trades_as_a_bare_object_is_wrapped(self):
        result = parse_response(
            json.dumps({"message": "x", "trades": {"ticker": "AAPL", "side": "buy",
                                                   "quantity": 2}})
        )
        assert len(result.trades) == 1
        assert result.trades[0].ticker == "AAPL"

    def test_trades_as_junk_is_dropped(self):
        result = parse_response(json.dumps({"message": "x", "trades": "buy some AAPL"}))
        assert result.trades == []

    def test_non_dict_items_in_the_trades_array_are_skipped(self):
        result = parse_response(
            json.dumps({"message": "x", "trades": ["AAPL", None,
                                                   {"ticker": "MSFT", "side": "buy",
                                                    "quantity": 1}]})
        )
        assert [t.ticker for t in result.trades] == ["MSFT"]

    def test_runaway_action_list_is_capped(self):
        trades = [{"ticker": "AAPL", "side": "buy", "quantity": 1} for _ in range(50)]
        result = parse_response(json.dumps({"message": "x", "trades": trades}))
        assert len(result.trades) == MAX_ACTIONS


class TestResponseFormatSchema:
    """The class doubles as the provider-side response_format."""

    def test_schema_constrains_side_and_action_to_enums(self):
        schema = LLMResponse.model_json_schema()
        defs = schema["$defs"]
        assert defs["TradeAction"]["properties"]["side"]["enum"] == ["buy", "sell"]
        assert defs["WatchlistChange"]["properties"]["action"]["enum"] == ["add", "remove"]

    def test_schema_exposes_the_three_top_level_fields(self):
        properties = LLMResponse.model_json_schema()["properties"]
        assert set(properties) == {"message", "trades", "watchlist_changes"}
