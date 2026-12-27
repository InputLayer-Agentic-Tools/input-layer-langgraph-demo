import contextlib

import pytest
from fakes import FakeInputLayer, ScriptedModel
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.agent import build_graph
from app.runner import AgentRunner


@pytest.fixture
def inputlayer(monkeypatch) -> FakeInputLayer:
    monkeypatch.setenv("INPUTLAYER_API_KEY", "idx_test")
    return FakeInputLayer()


@pytest.fixture
def model() -> ScriptedModel:
    return ScriptedModel(replies=[])


@pytest.fixture
def new_process(tmp_path, inputlayer, model):
    """Builds everything from the database file, as a new process would."""

    @contextlib.asynccontextmanager
    async def build():
        async with AsyncSqliteSaver.from_conn_string(f"{tmp_path}/test.db") as saver:
            client = inputlayer.client()
            yield AgentRunner(build_graph(model, client, saver), client)

    return build
