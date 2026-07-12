"""Fixtures for the LLM tests. Nothing here touches the network."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.chat import get_llm_client
from app.llm.client import LLMClient
from app.llm.prompt import ChatContext, build_context
from app.llm.schema import LLMResponse
from app.market import PriceCache


class StubLLMClient(LLMClient):
    """An LLMClient whose reply the test dictates. Records what it was asked."""

    def __init__(
        self,
        response: LLMResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.response = response or LLMResponse(message="ok")
        self.error = error
        self.calls: list[tuple[list[dict[str, str]], ChatContext]] = []

    async def complete(self, messages: list[dict[str, str]], context: ChatContext) -> LLMResponse:
        self.calls.append((messages, context))
        if self.error is not None:
            raise self.error
        return self.response

    @property
    def last_messages(self) -> list[dict[str, str]]:
        return self.calls[-1][0]

    @property
    def last_prompt_text(self) -> str:
        """Every message flattened — for asserting that state reached the model."""
        return "\n".join(message["content"] for message in self.last_messages)


@pytest.fixture
def stub_llm() -> StubLLMClient:
    return StubLLMClient()


@pytest.fixture
def chat_client(client: TestClient, stub_llm: StubLLMClient) -> Iterator[TestClient]:
    """The app's TestClient with the LLM replaced by a stub.

    The root `client` fixture clears dependency_overrides on teardown.
    """
    from app.main import app

    app.dependency_overrides[get_llm_client] = lambda: stub_llm
    yield client


@pytest.fixture
def context(db_conn: sqlite3.Connection, price_cache: PriceCache) -> ChatContext:
    """A ChatContext over the seeded test DB (all cash, 10 tickers watched)."""
    return build_context(db_conn, price_cache)
