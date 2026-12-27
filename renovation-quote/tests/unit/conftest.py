import contextlib

import pytest
from fakes import FakeAgents, FakeInputLayer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.graph import build_graph
from app.runner import QuoteRunner


@pytest.fixture
def inputlayer(monkeypatch) -> FakeInputLayer:
    monkeypatch.setenv("INPUTLAYER_API_KEY", "idx_test")
    monkeypatch.delenv("SANDBOX_PAYMENT", raising=False)
    return FakeInputLayer()


@pytest.fixture
def agents() -> FakeAgents:
    return FakeAgents()


@pytest.fixture
def new_process(tmp_path, inputlayer, agents):
    """Builds everything from the database file, as a new process would."""

    @contextlib.asynccontextmanager
    async def build():
        async with AsyncSqliteSaver.from_conn_string(f"{tmp_path}/test.db") as saver:
            client = inputlayer.client()
            graph = build_graph(agents, client, saver, tmp_path / "photos")
            runner = QuoteRunner(graph, client)
            await runner.load()
            yield runner

    return build
