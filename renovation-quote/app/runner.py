"""Starts the requests, claims the answers and resumes the graph."""

import asyncio
import contextlib
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot

from app.agents import Agents
from app.graph import build_graph
from app.inputlayer import InputLayerClient, InterviewRefused, RateLimited

logger = logging.getLogger(__name__)

DATA = Path("data")
RUN_SECONDS = 14 * 60  # a claim lasts 15 minutes
POLL_SECONDS = 10  # for the request that somebody has open
SLOW_POLL_SECONDS = 5 * 60  # for the others
MAX_FAILURES = 3
FIRST_NUMBER = 1042


class QuoteRunner:
    def __init__(self, graph: CompiledStateGraph, inputlayer: InputLayerClient):
        self.graph = graph
        self.inputlayer = inputlayer
        self.requests: dict[str, int] = {}  # thread id: number of the proposal
        self.running: set[str] = set()
        self.failures: dict[str, tuple[int, str]] = {}  # how many, and the last one
        self._locks: dict[str, asyncio.Lock] = {}
        self._due: dict[str, float] = {}
        self._quiet_until = 0.0  # the limit of requests is of the key, not of a request
        self._tasks: set[asyncio.Task] = set()

    async def load(self) -> None:
        """Finds the requests that another process started."""
        # The list has to end before the states are read: both use the same lock.
        first_steps = self.graph.checkpointer.alist(None, filter={"source": "input"})
        threads = {c.config["configurable"]["thread_id"] async for c in first_steps}
        states = {thread: await self.state(thread) for thread in threads}
        numbers = {t: s.values["number"] for t, s in states.items() if s.values}
        self.requests = dict(sorted(numbers.items(), key=lambda item: item[1]))

    def start(self, request: dict[str, str]) -> str:
        """Runs in the background, and returns the id of the request at once."""
        thread_id = uuid.uuid4().hex
        number = max(self.requests.values(), default=FIRST_NUMBER - 1) + 1
        self.requests[thread_id] = number
        self._background(self._start(thread_id, {"number": number, "request": request}))
        return thread_id

    async def check(self, thread_id: str) -> None:
        """Reads the answers that arrived, and goes on with a run that stopped halfway.

        Safe to call at any time in this process. The lock is for two answers that arrive
        together: resuming the same thread twice at the same time saves both answers and
        stops the graph. More than one process needs a lock that they share.
        """
        lock = self._locks.setdefault(thread_id, asyncio.Lock())
        async with lock:
            if self._gave_up(thread_id):
                return
            try:
                state = await self.state(thread_id)
                for pause in state.interrupts:
                    await self._resume(thread_id, pause)
                state = await self.state(thread_id)
                if state.next and not state.interrupts:
                    await self._run(thread_id, None)
            except RateLimited:
                raise
            except Exception as error:
                self._failed(thread_id, error)
            else:
                self.failures.pop(thread_id, None)

    async def resume(self, interview_id: int) -> None:
        """For the webhook, which only knows the interview."""
        for thread_id in list(self.requests):
            state = await self.state(thread_id)
            if any(p.value["id"] == interview_id for p in state.interrupts):
                await self.check(thread_id)

    def retry(self, thread_id: str) -> None:
        self.failures.pop(thread_id, None)
        self._background(self.check(thread_id))

    def opened(self, thread_id: str, now: bool = False) -> None:
        """Somebody is looking at this request, so its answers matter."""
        soon = time.monotonic() + (0 if now else POLL_SECONDS)
        self._due[thread_id] = min(self._due.get(thread_id, soon), soon)

    async def poll(self) -> None:
        """Asks InputLayer for news, forever. A webhook does the same without asking."""
        while True:
            now = time.monotonic()
            for thread_id in list(self.requests) if now >= self._quiet_until else []:
                if self._due.get(thread_id, 0) <= now and thread_id not in self.running:
                    self._due[thread_id] = now + SLOW_POLL_SECONDS
                    # In the background: a long run must not hold the other requests.
                    self._background(self._check_quietly(thread_id))
            await asyncio.sleep(1)

    async def _check_quietly(self, thread_id: str) -> None:
        try:
            await self.check(thread_id)
        except RateLimited as error:
            self._quiet_until = time.monotonic() + error.retry_after
            self._due[thread_id] = self._quiet_until

    async def state(self, thread_id: str) -> StateSnapshot:
        return await self.graph.aget_state(_config(thread_id))

    async def history(self, thread_id: str) -> list[StateSnapshot]:
        """Every state of a request, with the newest first."""
        states = [s async for s in self.graph.aget_state_history(_config(thread_id))]
        # Only aget_state shows a branch that is ready while the other one still waits.
        return [await self.state(thread_id), *states[1:]] if states else []

    async def _start(self, thread_id: str, first: dict[str, Any]) -> None:
        async with self._locks.setdefault(thread_id, asyncio.Lock()):
            try:
                await self._run(thread_id, first)
            except Exception as error:
                self._failed(thread_id, error)

    async def _resume(self, thread_id: str, pause: Any) -> None:
        interview_id = pause.value["id"]
        claim = await self.inputlayer.claim(interview_id)
        if not claim["claimed"]:
            if claim["reason"] == "finished":
                raise LookupError(
                    f"Interview {interview_id} was used by another database"
                )
            return  # nobody answered yet, or another process is doing this
        code = claim["claim_code"]
        result = {
            "status": claim["status"],
            "answers": claim.get("answers", []),
            "payment": _payment(claim),
        }
        try:
            await self._run(thread_id, Command(resume={pause.id: result}))
        finally:
            # Once the answers are in the database, this interview is done, also when a
            # later step failed: the next check goes on from the last step that worked.
            state = await self.state(thread_id)
            saved = all(p.id != pause.id for p in state.interrupts)
            end = self.inputlayer.finish if saved else self.inputlayer.release
            # Without this call, the claim ends by itself.
            with contextlib.suppress(RateLimited, httpx.HTTPError):
                await end(interview_id, code)

    async def _run(self, thread_id: str, step: Any) -> None:
        self.running.add(thread_id)
        try:
            async with asyncio.timeout(RUN_SECONDS):
                # sync: every step is in the database before the next one starts.
                await self.graph.ainvoke(
                    step, _config(thread_id), durability="sync", version="v2"
                )
        finally:
            self.running.discard(thread_id)

    def _failed(self, thread_id: str, error: Exception) -> None:
        logger.error("Request %s failed", thread_id, exc_info=error)
        count, _ = self.failures.get(thread_id, (0, ""))
        # What InputLayer refuses, such as the monthly limit, does not change by itself.
        final = isinstance(error, (InterviewRefused, PermissionError, LookupError))
        self.failures[thread_id] = (
            MAX_FAILURES if final else count + 1,
            f"{type(error).__name__}: {error}",
        )
        self.opened(thread_id)

    def _gave_up(self, thread_id: str) -> bool:
        return self.failures.get(thread_id, (0, ""))[0] >= MAX_FAILURES

    def _background(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


@contextlib.asynccontextmanager
async def open_runner() -> AsyncIterator[QuoteRunner]:
    DATA.mkdir(exist_ok=True)
    model = init_chat_model(os.getenv("MODEL") or "google_genai:gemini-4-hydrogen")
    inputlayer = InputLayerClient()
    async with AsyncSqliteSaver.from_conn_string(str(DATA / "demo.db")) as checkpointer:
        graph = build_graph(Agents(model), inputlayer, checkpointer, DATA / "photos")
        runner = QuoteRunner(graph, inputlayer)
        await runner.load()
        yield runner


def _payment(claim: dict[str, Any]) -> dict[str, Any] | None:
    """The payment belongs to the person, and this demo asks one person at a time."""
    people = claim.get("interviews") or [claim]
    return people[0].get("payment")


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}
