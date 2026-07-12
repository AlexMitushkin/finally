"""LLM clients: the live LiteLLM -> OpenRouter -> Cerebras path, and the mock.

Both implement :class:`LLMClient`, so the chat route never branches on the mode —
it just asks the factory for a client. The factory picks based on config:

    LLM_MOCK=true            -> MockLLMClient   (deterministic, no network)
    OPENROUTER_API_KEY set   -> LiteLLMClient   (real inference)
    neither                  -> LLMUnavailableError -> the route answers 503
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

from app import config
from app.llm.mock import generate_mock_response
from app.llm.prompt import ChatContext
from app.llm.schema import LLMResponse, parse_response

logger = logging.getLogger(__name__)

# PLAN §9 / cerebras skill: gpt-oss-120b via OpenRouter, pinned to Cerebras.
MODEL = "openrouter/openai/gpt-oss-120b"
EXTRA_BODY: dict[str, Any] = {"provider": {"order": ["cerebras"]}}
REASONING_EFFORT = "low"
REQUEST_TIMEOUT_SECONDS = 45.0

# Provider errors can be long and may embed request payloads — keep the 503 short.
MAX_REASON_LENGTH = 200


class LLMUnavailableError(RuntimeError):
    """The assistant could not be reached at all (no key, provider outage, timeout).

    Distinct from bad *content*: a model that returns garbage still gets a 200 with
    a degraded message. This exception is the only thing that becomes a 503.
    """


class LLMClient(ABC):
    """One call: messages in, a validated structured response out."""

    @abstractmethod
    async def complete(self, messages: list[dict[str, str]], context: ChatContext) -> LLMResponse:
        """Return the assistant's structured reply. Raises LLMUnavailableError on outage."""


def _failure_reason(exc: Exception) -> str:
    reason = f"{type(exc).__name__}: {exc}".strip()
    if len(reason) > MAX_REASON_LENGTH:
        reason = reason[:MAX_REASON_LENGTH].rstrip() + "..."
    return reason


def _extract_content(response: Any) -> str | None:
    """Pull the message content out of a completion, tolerating odd shapes."""
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, KeyError, TypeError):
        logger.warning("LLM response had no usable choices/message")
        return None
    return content if isinstance(content, str) else None


class LiteLLMClient(LLMClient):
    """Live inference via LiteLLM -> OpenRouter, pinned to the Cerebras provider."""

    def __init__(
        self,
        api_key: str,
        model: str = MODEL,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def complete(self, messages: list[dict[str, str]], context: ChatContext) -> LLMResponse:
        # Imported lazily: litellm is slow to import and must not tax app startup
        # (and tests patch `litellm.acompletion`, which this still resolves).
        import litellm

        try:
            response = await litellm.acompletion(
                model=self.model,
                messages=messages,
                response_format=LLMResponse,
                reasoning_effort=REASONING_EFFORT,
                extra_body=EXTRA_BODY,
                api_key=self.api_key,
                timeout=self.timeout,
            )
        except Exception as exc:  # provider/network/auth failure -> 503, never a 500
            logger.warning("LLM call failed: %s", _failure_reason(exc))
            raise LLMUnavailableError(_failure_reason(exc)) from exc

        # Content problems are NOT outages: parse_response degrades gracefully.
        return parse_response(_extract_content(response))


class MockLLMClient(LLMClient):
    """Deterministic offline assistant used by E2E tests and key-less development."""

    async def complete(self, messages: list[dict[str, str]], context: ChatContext) -> LLMResponse:
        user_message = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                user_message = message.get("content") or ""
                break
        return generate_mock_response(user_message, context)


def create_llm_client() -> LLMClient:
    """Build the client for the current configuration. Raises LLMUnavailableError if unusable."""
    if config.LLM_MOCK:
        return MockLLMClient()

    api_key = config.OPENROUTER_API_KEY
    if not api_key:
        raise LLMUnavailableError(
            "OPENROUTER_API_KEY is not set (or set LLM_MOCK=true to use the offline assistant)"
        )
    return LiteLLMClient(api_key=api_key)
