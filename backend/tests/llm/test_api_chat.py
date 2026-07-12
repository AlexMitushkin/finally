"""POST /api/chat and GET /api/chat/history — the exact shapes from CONTRACTS §5."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import config
from app.llm.client import LLMUnavailableError
from app.llm.schema import LLMResponse, TradeAction, WatchlistChange
from app.market import PriceCache
from tests.llm.conftest import StubLLMClient


class TestResponseShape:
    def test_plain_message(self, chat_client: TestClient, stub_llm: StubLLMClient):
        stub_llm.response = LLMResponse(message="You are 100% cash.")

        response = chat_client.post("/api/chat", json={"message": "how am I doing?"})

        assert response.status_code == 200
        body = response.json()
        assert body["message"] == "You are 100% cash."
        assert body["actions"] == {"trades": [], "watchlist_changes": []}
        assert body["created_at"].endswith("Z")
        assert set(body) == {"message", "actions", "created_at"}

    def test_executed_trade_shape(self, chat_client: TestClient, stub_llm: StubLLMClient):
        stub_llm.response = LLMResponse(
            message="Bought 5 NVDA.",
            trades=[TradeAction(ticker="NVDA", side="buy", quantity=5)],
        )

        body = chat_client.post("/api/chat", json={"message": "buy 5 nvda"}).json()

        assert body["actions"]["trades"] == [
            {
                "ticker": "NVDA",
                "side": "buy",
                "quantity": 5.0,
                "status": "executed",
                "price": 800.0,
                "error": None,
            }
        ]

    def test_watchlist_change_shape(self, chat_client: TestClient, stub_llm: StubLLMClient):
        stub_llm.response = LLMResponse(
            message="Tracking PYPL.",
            watchlist_changes=[WatchlistChange(ticker="PYPL", action="add")],
        )

        body = chat_client.post("/api/chat", json={"message": "watch pypl"}).json()

        assert body["actions"]["watchlist_changes"] == [
            {"ticker": "PYPL", "action": "add", "status": "executed", "error": None}
        ]


class TestAutoExecution:
    def test_a_trade_actually_moves_cash_and_positions(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(
            message="Buying.",
            trades=[TradeAction(ticker="AAPL", side="buy", quantity=10)],
        )

        chat_client.post("/api/chat", json={"message": "buy 10 aapl"})

        portfolio = chat_client.get("/api/portfolio").json()
        assert portfolio["cash_balance"] == 8100.0  # 10000 - 10 * 190
        assert portfolio["positions"][0]["ticker"] == "AAPL"
        assert portfolio["positions"][0]["quantity"] == 10.0

    def test_a_watchlist_add_shows_up_in_the_watchlist(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(
            message="Added.",
            watchlist_changes=[WatchlistChange(ticker="PYPL", action="add")],
        )

        chat_client.post("/api/chat", json={"message": "add pypl"})

        tickers = [item["ticker"] for item in chat_client.get("/api/watchlist").json()["watchlist"]]
        assert "PYPL" in tickers

    def test_insufficient_cash_is_a_200_with_a_failed_action(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(
            message="Bought 100 NVDA!",  # the model over-promises...
            trades=[TradeAction(ticker="NVDA", side="buy", quantity=100)],
        )

        response = chat_client.post("/api/chat", json={"message": "buy 100 nvda"})

        assert response.status_code == 200  # NOT an HTTP error
        body = response.json()
        failed = body["actions"]["trades"][0]
        assert failed["status"] == "failed"
        assert failed["price"] is None
        assert failed["error"] == "Insufficient cash: need $80,000.00, have $10,000.00."
        # ...and the visible message is corrected so the user is not misled.
        assert "Insufficient cash" in body["message"]
        assert chat_client.get("/api/portfolio").json()["cash_balance"] == 10000.0

    def test_malformed_model_output_never_500s(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        # Garbage in every field the model controls.
        stub_llm.response = LLMResponse(
            message="",
            trades=[TradeAction(ticker="", side="short", quantity=-3)],
            watchlist_changes=[WatchlistChange(ticker="PYPL", action="frobnicate")],
        )

        response = chat_client.post("/api/chat", json={"message": "do something weird"})

        assert response.status_code == 200
        body = response.json()
        assert body["actions"]["trades"][0]["status"] == "failed"
        assert body["actions"]["watchlist_changes"][0]["status"] == "failed"
        assert body["message"]


class TestPromptContext:
    def test_portfolio_state_reaches_the_model(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        chat_client.post("/api/portfolio/trade",
                         json={"ticker": "AAPL", "side": "buy", "quantity": 10})

        chat_client.post("/api/chat", json={"message": "how am I doing?"})

        prompt = stub_llm.last_prompt_text
        assert "CURRENT PORTFOLIO STATE" in prompt
        assert "AAPL" in prompt
        assert "$8,100.00" in prompt  # live cash after the trade
        assert "how am I doing?" in prompt

    def test_conversation_history_is_replayed(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(message="First reply.")
        chat_client.post("/api/chat", json={"message": "first question"})

        chat_client.post("/api/chat", json={"message": "second question"})

        roles = [m["role"] for m in stub_llm.last_messages]
        assert roles == ["system", "user", "assistant", "user"]
        contents = [m["content"] for m in stub_llm.last_messages]
        assert contents[1] == "first question"
        assert contents[2] == "First reply."
        assert contents[3] == "second question"


class TestPersistence:
    def test_both_turns_are_stored_in_order(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(message="Hi there.")

        chat_client.post("/api/chat", json={"message": "hello"})

        messages = chat_client.get("/api/chat/history").json()["messages"]
        assert [m["role"] for m in messages] == ["user", "assistant"]
        assert messages[0]["content"] == "hello"
        assert messages[0]["actions"] is None
        assert messages[1]["content"] == "Hi there."
        assert messages[1]["actions"] == {"trades": [], "watchlist_changes": []}
        assert all(m["id"] and m["created_at"].endswith("Z") for m in messages)

    def test_actions_are_persisted_on_the_assistant_row(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.response = LLMResponse(
            message="Buying.",
            trades=[TradeAction(ticker="AAPL", side="buy", quantity=2)],
        )

        chat_client.post("/api/chat", json={"message": "buy 2 aapl"})

        assistant = chat_client.get("/api/chat/history").json()["messages"][1]
        assert assistant["actions"]["trades"][0]["ticker"] == "AAPL"
        assert assistant["actions"]["trades"][0]["status"] == "executed"

    def test_history_is_oldest_first_across_exchanges(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        for i in range(3):
            stub_llm.response = LLMResponse(message=f"reply {i}")
            chat_client.post("/api/chat", json={"message": f"question {i}"})

        messages = chat_client.get("/api/chat/history").json()["messages"]
        assert [m["content"] for m in messages] == [
            "question 0", "reply 0",
            "question 1", "reply 1",
            "question 2", "reply 2",
        ]

    def test_history_limit_returns_the_most_recent_messages(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        for i in range(5):
            stub_llm.response = LLMResponse(message=f"reply {i}")
            chat_client.post("/api/chat", json={"message": f"question {i}"})

        messages = chat_client.get("/api/chat/history?limit=2").json()["messages"]
        assert [m["content"] for m in messages] == ["question 4", "reply 4"]

    def test_empty_history(self, chat_client: TestClient):
        assert chat_client.get("/api/chat/history").json() == {"messages": []}

    def test_the_stored_message_matches_the_returned_one(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        # Including the appended failure note.
        stub_llm.response = LLMResponse(
            message="Bought it!",
            trades=[TradeAction(ticker="NVDA", side="buy", quantity=100)],
        )

        returned = chat_client.post("/api/chat", json={"message": "buy 100 nvda"}).json()
        stored = chat_client.get("/api/chat/history").json()["messages"][1]
        assert stored["content"] == returned["message"]
        assert stored["created_at"] == returned["created_at"]

    def test_corrupt_actions_json_degrades_to_null(
        self, chat_client: TestClient, db_conn: sqlite3.Connection
    ):
        db_conn.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES ('x', 'default', 'assistant', 'hi', '{not json', '2026-07-12T10:00:00Z')"
        )
        db_conn.commit()

        response = chat_client.get("/api/chat/history")
        assert response.status_code == 200
        assert response.json()["messages"][0]["actions"] is None


class TestUnavailable:
    def test_provider_outage_is_a_503(self, chat_client: TestClient, stub_llm: StubLLMClient):
        stub_llm.error = LLMUnavailableError("APIConnectionError: provider is down")

        response = chat_client.post("/api/chat", json={"message": "hi"})

        assert response.status_code == 503
        assert response.json()["detail"] == (
            "AI assistant unavailable: APIConnectionError: provider is down"
        )

    def test_an_unexpected_client_error_is_a_503_not_a_500(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.error = RuntimeError("something exploded inside the client")

        response = chat_client.post("/api/chat", json={"message": "hi"})

        assert response.status_code == 503
        assert response.json()["detail"].startswith("AI assistant unavailable")

    def test_missing_api_key_without_mock_mode_is_a_503(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ):
        # No dependency override here: the real factory runs.
        monkeypatch.setattr(config, "LLM_MOCK", False)
        monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)

        response = client.post("/api/chat", json={"message": "hi"})

        assert response.status_code == 503
        assert "OPENROUTER_API_KEY" in response.json()["detail"]
        assert response.json()["detail"].startswith("AI assistant unavailable")

    def test_a_failed_call_persists_nothing(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        stub_llm.error = LLMUnavailableError("down")

        chat_client.post("/api/chat", json={"message": "hi"})

        assert chat_client.get("/api/chat/history").json()["messages"] == []


class TestValidation:
    @pytest.mark.parametrize("payload", [{}, {"message": ""}, {"message": "   "},
                                         {"message": "x" * 2001}])
    def test_bad_request_bodies_are_rejected(self, chat_client: TestClient, payload):
        assert chat_client.post("/api/chat", json=payload).status_code == 422

    def test_whitespace_is_stripped_from_the_message(
        self, chat_client: TestClient, stub_llm: StubLLMClient
    ):
        chat_client.post("/api/chat", json={"message": "  buy 5 AAPL  "})
        assert stub_llm.last_messages[-1]["content"] == "buy 5 AAPL"


class TestMockModeEndToEnd:
    """LLM_MOCK=true through the real factory — what the Playwright suite exercises."""

    @pytest.fixture(autouse=True)
    def _mock_mode(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(config, "LLM_MOCK", True)
        monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)

    def test_buy_intent_executes_a_real_trade(self, client: TestClient):
        response = client.post("/api/chat", json={"message": "buy 5 shares of AAPL"})

        assert response.status_code == 200
        body = response.json()
        trade = body["actions"]["trades"][0]
        assert (trade["ticker"], trade["side"], trade["quantity"]) == ("AAPL", "buy", 5.0)
        assert trade["status"] == "executed"
        assert trade["price"] == 190.0

        portfolio = client.get("/api/portfolio").json()
        assert portfolio["cash_balance"] == 9050.0  # 10000 - 5 * 190

    def test_sell_intent(self, client: TestClient):
        client.post("/api/chat", json={"message": "buy 5 AAPL"})

        body = client.post("/api/chat", json={"message": "sell 2 AAPL"}).json()

        assert body["actions"]["trades"][0]["side"] == "sell"
        assert client.get("/api/portfolio").json()["positions"][0]["quantity"] == 3.0

    def test_watchlist_add_intent(self, client: TestClient):
        body = client.post("/api/chat", json={"message": "add PYPL to my watchlist"}).json()

        assert body["actions"]["watchlist_changes"][0] == {
            "ticker": "PYPL", "action": "add", "status": "executed", "error": None
        }
        tickers = [i["ticker"] for i in client.get("/api/watchlist").json()["watchlist"]]
        assert "PYPL" in tickers

    def test_portfolio_question_answers_with_live_numbers(self, client: TestClient):
        body = client.post("/api/chat", json={"message": "how is my portfolio doing?"}).json()

        assert "$10,000.00" in body["message"]
        assert body["actions"] == {"trades": [], "watchlist_changes": []}

    def test_unaffordable_trade_fails_with_a_200(self, client: TestClient):
        body = client.post("/api/chat", json={"message": "buy 100 NVDA"}).json()

        failed = body["actions"]["trades"][0]
        assert failed["status"] == "failed"
        assert "Insufficient cash" in failed["error"]
        assert "Insufficient cash" in body["message"]

    def test_mock_mode_is_deterministic_over_the_api(self, client: TestClient,
                                                     price_cache: PriceCache):
        first = client.post("/api/chat", json={"message": "what is my cash balance?"}).json()
        second = client.post("/api/chat", json={"message": "what is my cash balance?"}).json()
        assert first["message"] == second["message"]
