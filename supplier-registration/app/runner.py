"""Starts the agent, and resumes it when the interview is over."""

import asyncio
import contextlib
import html
import os
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent import build_graph
from app.inputlayer import InputLayerClient, RateLimited

DATABASE = "demo.db"
RUN_SECONDS = 14 * 60  # a claim lasts 15 minutes


class AlreadyClaimed(Exception):
    """Another process is resuming the agent, or already did it."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class AgentRunner:
    def __init__(self, graph: CompiledStateGraph, inputlayer: InputLayerClient):
        self.graph = graph
        self.inputlayer = inputlayer

    async def start(self, text: str) -> dict[str, Any]:
        """Runs until the agent finishes or pauses."""
        message = {"role": "user", "content": text}
        return await self._run(uuid.uuid4().hex, {"messages": [message]})

    async def resume(self, interview_id: int) -> dict[str, Any] | None:
        """Resumes the agent. Returns None while the person did not answer.

        Safe to call twice, in two machines: InputLayer lets only one process claim the
        interview, and takes the claim back if that process dies.
        """
        claim = await self.inputlayer.claim(interview_id)
        if not claim["claimed"]:
            if claim["reason"] == "not_ready":
                return None
            raise AlreadyClaimed(claim["reason"])

        try:
            async with asyncio.timeout(RUN_SECONDS):
                result = await self._continue(claim)
        except BaseException:
            await self.inputlayer.release(interview_id, claim["claim_code"])
            raise
        # The run is saved, so its result matters more than this. Without it, the claim
        # ends by itself.
        with contextlib.suppress(RateLimited, httpx.HTTPError):
            await self.inputlayer.finish(interview_id, claim["claim_code"])
        return result

    async def waiting(self) -> list[int]:
        """The interviews that an unfinished run of this database still needs."""
        # The list has to end before the states are read: both use the same lock.
        first_steps = self.graph.checkpointer.alist(None, filter={"source": "input"})
        threads = {c.config["configurable"]["thread_id"] async for c in first_steps}
        states = [await self.graph.aget_state(_config(t)) for t in threads]
        return sorted(
            s.values["interview"]["id"]
            for s in states
            if s.next and s.values.get("interview")
        )

    async def _continue(self, claim: dict[str, Any]) -> dict[str, Any]:
        thread_id = claim["client_reference"]
        state = await self.graph.aget_state(_config(thread_id))
        if not state.values:
            raise LookupError(f"No run {thread_id!r} in {DATABASE}")
        for pause in state.interrupts:
            if pause.value["interview_id"] == claim["id"]:
                return await self._run(
                    thread_id, Command(resume={pause.id: _answers(claim)})
                )
        if state.next and not state.interrupts:
            # The answers were saved, and then the run failed. It goes on from there.
            return await self._run(thread_id, None)
        return _summary(state.values, state.interrupts)

    async def _run(self, thread_id: str, step: Any) -> dict[str, Any]:
        # sync: every step is in the database before the next one starts.
        result = await self.graph.ainvoke(
            step, _config(thread_id), durability="sync", version="v2"
        )
        return _summary(result.value, result.interrupts)


@contextlib.asynccontextmanager
async def open_runner() -> AsyncIterator[AgentRunner]:
    model = init_chat_model(os.getenv("MODEL") or "google_genai:gemini-4-hydrogen")
    inputlayer = InputLayerClient()
    async with AsyncSqliteSaver.from_conn_string(DATABASE) as checkpointer:
        yield AgentRunner(build_graph(model, inputlayer, checkpointer), inputlayer)


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _summary(values: dict[str, Any], interrupts: tuple) -> dict[str, Any]:
    """What the agent said, and the link that waits for an answer, if there is one."""
    url = interrupts[0].value["url"] if interrupts else None
    return {"said": values["messages"][-1].text if not url else "", "url": url}


def _answers(claim: dict[str, Any]) -> dict[str, Any]:
    answers = [
        {
            "label": a["label"],
            "question": a["question"],
            "answer": _plain(a["answer"]) if a["type"] == "LT" else a["answer"],
        }
        for a in claim.get("answers", [])
    ]
    return {"status": claim["status"], "answers": answers}


def _plain(text: str) -> str:
    """A long text comes as HTML from the editor of the interview."""
    without_tags = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()
