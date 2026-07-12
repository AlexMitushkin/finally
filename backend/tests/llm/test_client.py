"""The live LiteLLM path (fully mocked — never hits the network) and the factory."""

from __future__ import annotations

import json
from types import SimpleNamespace

import litellm
import pytest

from app import config
from app.llm.client import (
    EXTRA_BODY,
    MODEL,
    LiteLLMClient,
    LLMUnavailableError,
    MockLLMClient,
    create_llm_client,
)
from app.llm.prompt import ChatContext
from app.llm.schema import EMPTY_RESPONSE_MESSAGE, LLMResponse


def fake_completion(content: str | None):
    """A stand-in for litellm's ModelResponse."""
    message = SimpleNamespace(content=content)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def captured_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Patch litellm.acompletion to record kwargs and return a canned reply."""
    calls: list[dict] = []

    async def _acompletion(**kwargs):
        calls.append(kwargs)
        return fake_completion(json.dumps({"message": "Hello from the model."}))

    monkeypatch.setattr(litellm, "acompletion", _acompletion)
    return calls


class TestLiteLLMClientRequest:
    async def test_calls_cerebras_with_structured_outputs(
        self, captured_calls: list[dict], context: ChatContext
    ):
        client = LiteLLMClient(api_key="sk-test")
        messages = [{"role": "user", "content": "hi"}]

        result = await client.complete(messages, context)

        assert result.message == "Hello from the model."
        assert len(captured_calls) == 1
        kwargs = captured_calls[0]
        # PLAN §9 / the cerebras skill: gpt-oss-120b via OpenRouter, pinned to Cerebras,
        # with the Pydantic schema as the response_format.
        assert kwargs["model"] == MODEL == "openrouter/openai/gpt-oss-120b"
        assert kwargs["extra_body"] == EXTRA_BODY == {"provider": {"order": ["cerebras"]}}
        assert kwargs["response_format"] is LLMResponse
        assert kwargs["messages"] == messages
        assert kwargs["api_key"] == "sk-test"
        assert kwargs["reasoning_effort"] == "low"
        assert kwargs["timeout"] > 0

    async def test_model_output_is_parsed_into_actions(
        self, monkeypatch: pytest.MonkeyPatch, context: ChatContext
    ):
        payload = {
            "message": "Buying.",
            "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 5}],
            "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
        }

        async def _acompletion(**_kwargs):
            return fake_completion(json.dumps(payload))

        monkeypatch.setattr(litellm, "acompletion", _acompletion)

        result = await LiteLLMClient(api_key="sk-test").complete([], context)
        assert result.trades[0].ticker == "AAPL"
        assert result.watchlist_changes[0].action == "add"


class TestLiteLLMClientFailures:
    @pytest.mark.parametrize(
        "error",
        [
            RuntimeError("connection reset"),
            TimeoutError("timed out"),
            ValueError("401 Unauthorized: invalid api key"),
        ],
    )
    async def test_provider_errors_become_llm_unavailable(
        self, monkeypatch: pytest.MonkeyPatch, context: ChatContext, error: Exception
    ):
        async def _acompletion(**_kwargs):
            raise error

        monkeypatch.setattr(litellm, "acompletion", _acompletion)

        with pytest.raises(LLMUnavailableError) as excinfo:
            await LiteLLMClient(api_key="sk-test").complete([], context)
        assert type(error).__name__ in str(excinfo.value)

    async def test_long_provider_errors_are_truncated(
        self, monkeypatch: pytest.MonkeyPatch, context: ChatContext
    ):
        async def _acompletion(**_kwargs):
            raise RuntimeError("x" * 5000)

        monkeypatch.setattr(litellm, "acompletion", _acompletion)

        with pytest.raises(LLMUnavailableError) as excinfo:
            await LiteLLMClient(api_key="sk-test").complete([], context)
        assert len(str(excinfo.value)) < 300

    @pytest.mark.parametrize("content", [None, "", "not json at all"])
    async def test_bad_content_is_not_an_outage(
        self, monkeypatch: pytest.MonkeyPatch, context: ChatContext, content
    ):
        # Content problems degrade into a message; only transport problems are 503s.
        async def _acompletion(**_kwargs):
            return fake_completion(content)

        monkeypatch.setattr(litellm, "acompletion", _acompletion)

        result = await LiteLLMClient(api_key="sk-test").complete([], context)
        assert isinstance(result, LLMResponse)
        assert result.message
        assert result.has_actions is False

    async def test_malformed_completion_object_does_not_raise(
        self, monkeypatch: pytest.MonkeyPatch, context: ChatContext
    ):
        async def _acompletion(**_kwargs):
            return SimpleNamespace(choices=[])  # no choices at all

        monkeypatch.setattr(litellm, "acompletion", _acompletion)

        result = await LiteLLMClient(api_key="sk-test").complete([], context)
        assert result.message == EMPTY_RESPONSE_MESSAGE


class TestMockClient:
    async def test_reads_the_last_user_message(self, context: ChatContext):
        messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "old turn"},
            {"role": "assistant", "content": "old reply"},
            {"role": "user", "content": "buy 5 AAPL"},
        ]
        result = await MockLLMClient().complete(messages, context)
        assert result.trades[0].ticker == "AAPL"
        assert result.trades[0].quantity == 5.0

    async def test_no_user_message_is_survivable(self, context: ChatContext):
        result = await MockLLMClient().complete([{"role": "system", "content": "x"}], context)
        assert result.message
        assert result.has_actions is False


class TestFactory:
    def test_mock_mode_wins(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(config, "LLM_MOCK", True)
        monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-real")
        assert isinstance(create_llm_client(), MockLLMClient)

    def test_live_client_when_a_key_is_present(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(config, "LLM_MOCK", False)
        monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-real")
        client = create_llm_client()
        assert isinstance(client, LiteLLMClient)
        assert client.api_key == "sk-real"
        assert client.model == MODEL

    def test_missing_key_without_mock_mode_is_unavailable(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(config, "LLM_MOCK", False)
        monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
        with pytest.raises(LLMUnavailableError, match="OPENROUTER_API_KEY"):
            create_llm_client()
