"""The whole process: four agents, three people and one calculator.

A node that creates an interview is never the node that waits for it. LangGraph runs a
paused node again, from its first line, when it resumes: the person would get a second
interview.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from app import calculator, interviews, photos
from app.agents import Agents, Change
from app.inputlayer import InputLayerClient, InterviewRefused
from app.interviews import ACCEPT, ADJUST, APPROVE, CHANGE, REJECT
from app.state import REVIEWERS, SERVICES, SPECIALISTS, State

MAX_QUESTIONS = 12  # of each specialist, only to stop a model that goes wrong
MAX_RETURNS = 2  # of the final check, for each request
ASK = {service: f"ask_{name}" for service, name in SPECIALISTS.items()}
ESTIMATE = {service: f"estimate_{name}" for service, name in SPECIALISTS.items()}


class RealPayment(Exception):
    """InputLayer would charge real money, and this demo never does."""


def build_graph(
    agents: Agents,
    inputlayer: InputLayerClient,
    checkpointer: BaseCheckpointSaver,
    photo_folder: Path,
) -> CompiledStateGraph:
    async def triage(state: State) -> Command:
        found = await agents.triage(state["request"])
        work = {
            s: " ".join(p.work.strip() for p in found.parts if p.service == s)
            for s in SERVICES
            if any(p.service == s for p in found.parts)
        }
        services = list(work)
        if not services:
            return _close("The request does not need any of our services.")
        log = [f"The manager found: {_names(services)}."]
        log += [f"{SERVICES[s]}: {work[s]}" for s in services]
        if found.outside:
            log.append(f"Not done by us: {', '.join(found.outside)}.")
        return Command(
            goto=[ASK[s] for s in services],
            update={
                "proposed": services,
                "work": work,
                "outside": found.outside,
                "facts": {"area_m2": found.area_m2, "home_type": found.home_type},
                "log": log,
            },
        )

    def ask(service: str) -> Callable:
        async def node(state: State) -> dict[str, Any]:
            asked = await agents.questions(service, state["request"], state["work"])
            questions = [q.model_dump() for q in asked.questions if q.question.strip()]
            return {"questions": {service: questions[:MAX_QUESTIONS]}}

        return node

    async def merge_questions(state: State) -> dict[str, Any]:
        """The same customer answers everything, so nothing is asked twice."""
        by_id = {
            f"{service}_{i}": q["question"]
            for service in state["proposed"]
            for i, q in enumerate(state["questions"][service])
        }
        remove = set()
        if len(state["proposed"]) > 1 and by_id:
            remove = set((await agents.repeated(by_id)).ids)
        return {
            "questions": {
                service: [
                    q
                    for i, q in enumerate(state["questions"][service])
                    if f"{service}_{i}" not in remove
                ]
                for service in state["proposed"]
            }
        }

    async def open_details(state: State, config: RunnableConfig) -> dict[str, Any]:
        return await _open("details", interviews.details(state), config)

    async def open_technical(state: State, config: RunnableConfig) -> dict[str, Any]:
        # The links of the photos expire, so each version asks for new ones.
        details = await inputlayer.get_interview(state["interviews"]["details"]["id"])
        files = interviews.read_details(details, state["proposed"])["files"]
        links = [f["url"] for topic in files.values() for f in topic]
        review = interviews.technical(state, links)
        return await _open(_key("technical", state), review, config)

    async def open_commercial(state: State, config: RunnableConfig) -> dict[str, Any]:
        review = interviews.commercial(state)
        return await _open(_key("commercial", state), review, config)

    async def open_proposal(state: State, config: RunnableConfig) -> dict[str, Any]:
        key = _key("proposal", state)
        wanted = interviews.sandbox_payment()
        if wanted:
            try:
                return await _open(key, interviews.proposal(state, charge=True), config)
            except InterviewRefused as refused:
                if not _only_about_the_payment(refused):
                    raise
            except RealPayment:
                pass  # nobody gets that link
        # This workspace has no test payments: a message takes the place of the screen,
        # and says how to get it.
        opened = await _open(key, interviews.proposal(state, no_stripe=wanted), config)
        return opened | ({"log": [interviews.NO_STRIPE]} if wanted else {})

    async def _open(
        key: str, interview: dict[str, Any], config: RunnableConfig
    ) -> dict[str, Any]:
        arguments = interview.pop("arguments")
        created = await inputlayer.create_interview(
            **arguments,
            language="en",
            # Comes back with the answers and says which paused run to resume.
            client_reference=config["configurable"]["thread_id"],
        )
        if "payment" in arguments and created["payment"]["test"] is not True:
            raise RealPayment
        opened = interview | {"id": created["id"], "url": created["interview_url"]}
        return {"interviews": {key: opened}}

    def wait(kind: str) -> Callable:
        def node(state: State) -> dict[str, Any]:
            key = _key(kind, state)
            result = interrupt({"key": key, "id": state["interviews"][key]["id"]})
            return {"results": {key: result}}

        return node

    async def read_details(state: State, config: RunnableConfig) -> Command:
        details = state["results"]["details"]
        if details["status"] != "completed":
            return _close(_no_answer(details, "The customer"))
        # Read again: the links of the photos expire, and this node can run much later.
        result = await inputlayer.get_interview(state["interviews"]["details"]["id"])
        read = interviews.read_details(result, state["proposed"])
        scope, work = read["scope"], {**state.get("work", {})}
        log = []
        if read["comment"]:
            log.append(f"The customer adds: {read['comment']}")
            found = await agents.comment(
                {
                    "comment": read["comment"],
                    "services_in_the_quote": scope,
                    "work": work,
                    "done_by_other_companies": state.get("outside", []),
                    "request": state["request"]["description"],
                }
            )
            # A clear no in the form is worth more than what a model reads in a comment.
            out = {*scope, *read["declined"]}
            added = {p.service: p.work for p in found.add if p.service not in out}
            scope = [s for s in SERVICES if s in scope or s in added]
            work |= added
            log += [
                f"The manager added {SERVICES[s].lower()}: {added[s]}" for s in added
            ]
        if not scope:
            return _close("The customer did not choose any service.", log=log)
        folder = photo_folder / config["configurable"]["thread_id"]
        saved = {
            topic: await _save_photos(files, folder, topic)
            for topic, files in read["files"].items()
        }
        return Command(
            goto=[ESTIMATE[s] for s in scope],
            update={
                "scope": scope,
                "work": work,
                "answers": read["answers"],
                "photos": saved,
                "version": 1,
                "todo": scope,
                "feedback": [],
                "returns": 0,
                "log": [*log, f"The quote has: {_names(scope)}."],
            },
        )

    def estimate(service: str) -> Callable:
        async def node(state: State) -> dict[str, Any]:
            context = {
                "request": state["request"]["description"],
                "about_the_room": state["answers"]["general"],
                "about_your_part": state["answers"].get(service, []),
            }
            if work := state.get("work"):
                context["work"] = work  # of everybody, so that nobody does it twice
            if previous := state.get("estimates", {}).get(service):
                context["previous_estimate"] = previous
            if comments := [
                f["comment"] for f in state["feedback"] if service in f["services"]
            ]:
                context["comments"] = comments
            files = [
                Path(file)
                for topic in ("general", service)
                for file in state["photos"].get(topic, [])
            ]
            made = await agents.estimate(service, context, files)
            total = calculator.with_totals(made.model_dump())
            return {"estimates": {service: total | {"version": state["version"]}}}

        return node

    def calculate(state: State) -> dict[str, Any]:
        quote = calculator.quote(state["estimates"], state["scope"])
        total = calculator.usd(quote["total"])
        return {"quote": quote, "log": [f"Version {state['version']}: {total}."]}

    async def check_overlaps(state: State) -> dict[str, Any]:
        if len(state["scope"]) == 1:
            return {"overlaps": []}
        return {"overlaps": (await agents.overlaps(_in_scope(state))).notes}

    def evaluate(state: State) -> Command:
        """Runs only when both reviewers answered this version."""
        reviews = {
            kind: state["results"][_key(kind, state)]
            for kind in ("technical", "commercial")
        }
        for kind, result in reviews.items():
            if result["status"] != "completed":  # expired or canceled
                return _close(_no_answer(result, REVIEWERS[kind]))
        read = {
            kind: interviews.read_review(result) for kind, result in reviews.items()
        }
        log = [
            " ".join(
                [f"{REVIEWERS[kind]}: {review['decision'].lower()}.", *review["notes"]]
            )
            for kind, review in read.items()
        ]
        for kind, review in read.items():
            if review["decision"] == REJECT:
                reason = f"{REVIEWERS[kind]} rejected it: {review['comment']}"
                return _close(reason, log=log)
        feedback = [
            {
                "from": REVIEWERS[kind],
                "services": review["services"],
                "comment": review["comment"],
            }
            for kind, review in read.items()
            if review["decision"] == ADJUST
        ]
        if feedback:
            return Command(goto="revise", update={"feedback": feedback, "log": log})
        if any(review["decision"] != APPROVE for review in read.values()):
            raise ValueError("A review came without a decision")
        return Command(goto="consolidate", update={"log": log})

    async def _read_change(state: State, feedback: dict[str, Any]) -> Change:
        """The manager reads the comment: the form cannot know what is missing."""
        return await agents.change(
            {
                "from": feedback["from"],
                "comment": feedback["comment"],
                "marked_services": feedback["services"],
                "services_in_the_quote": state["scope"],
                "work": state.get("work", {}),
                "done_by_other_companies": state.get("outside", []),
                "request": state["request"]["description"],
            }
        )

    async def revise(state: State) -> Command:
        """Only the affected specialists work again. Both reviewers see the new version."""
        scope, feedback = state["scope"], state["feedback"]
        work, log = {**state.get("work", {})}, []
        # The final check is of the manager, who already said who has to work.
        if feedback[0]["from"] != "Final check":
            changes = await asyncio.gather(*(_read_change(state, f) for f in feedback))
            added = {p.service: p.work for c in changes for p in c.add}
            removed = {s for c in changes for s in c.remove}
            if feedback[0]["from"] != "Customer":
                removed = set()  # only the customer gives up a service
            scope = [
                s for s in SERVICES if (s in scope and s not in removed) or s in added
            ]
            if not scope:
                reason = feedback[0]["comment"]
                return _close(f"The customer gave up all the services: {reason}")
            new = [s for s in scope if s not in state["scope"]]
            work |= {s: added[s] for s in new}
            log = [f"The manager added {SERVICES[s].lower()}: {work[s]}" for s in new]
            feedback = [
                f | {"services": _affected(f, change, scope, state["scope"])}
                for f, change in zip(feedback, changes, strict=True)
            ]
        todo = [s for s in scope if any(s in f["services"] for f in feedback)]
        if todo:
            log.append(f"Back to work: {_names(todo)}.")
        return Command(
            goto=[ESTIMATE[s] for s in todo] or "calculate",
            update={
                "scope": scope,
                "work": work,
                "todo": todo,
                "feedback": feedback,
                "log": log,
                "version": state["version"] + 1,
                "plan": {},  # the old proposal is not valid anymore
            },
        )

    async def consolidate(state: State) -> Command:
        """Last look before the customer sees it: do the approved parts fit together?"""
        if calculator.quote(state["estimates"], state["scope"]) != state["quote"]:
            raise ValueError("The estimates are not the ones that were approved")
        check = await agents.final_check(_in_scope(state), state.get("outside", []))
        feedback = [
            {
                "from": "Final check",
                # Without a service that we know, everybody looks at it.
                "services": [s for s in p.services if s in state["scope"]]
                or state["scope"],
                "comment": p.problem,
            }
            for p in check.problems
        ]
        if feedback:
            reasons = " ".join(f["comment"] for f in feedback)
            if state["returns"] == MAX_RETURNS:
                return _close(f"The services still do not fit together: {reasons}")
            return Command(
                goto="revise",
                update={
                    "feedback": feedback,
                    "returns": state["returns"] + 1,
                    "log": [f"Final check, back to review: {reasons}"],
                },
            )
        technical = interviews.read_review(state["results"][_key("technical", state)])
        conditions = [*check.conditions]
        if technical["visit"]:
            conditions.append("The work starts after a visit to confirm the estimate.")
        if technical["dependency"]:
            conditions.append(technical["dependency"])
        plan = check.model_dump(include={"sequence", "working_days"})
        return Command(
            goto="open_proposal", update={"plan": plan | {"conditions": conditions}}
        )

    def read_decision(state: State) -> Command:
        result = state["results"][_key("proposal", state)]
        if result["status"] != "completed":
            return _close(_no_answer(result, "The customer"))
        read = interviews.read_proposal(result)
        if read["decision"] == CHANGE:
            feedback = {"from": "Customer", "services": [], "comment": read["comment"]}
            log = [f"The customer wants a change: {read['comment']}"]
            return Command(goto="revise", update={"feedback": [feedback], "log": log})
        if read["decision"] == ACCEPT:
            payment = result["payment"]
            if payment and payment["status"] != "paid":
                raise ValueError(f"The deposit is {payment['status']}")
            deposit = calculator.usd(state["quote"]["deposit"])
            how = "test payment" if payment else "demonstration payment"
            reason = f"Deposit of {deposit} confirmed ({how})."
            return Command(goto="contracted", update={"outcome": {"reason": reason}})
        return _close(f"The customer declined. {read['comment']}".strip())

    def contracted(state: State) -> dict[str, Any]:
        return _finish("contracted", state)

    def closed(state: State) -> dict[str, Any]:
        return _finish("closed", state)

    graph = StateGraph(State)
    graph.add_node("triage", triage, destinations=(*ASK.values(), "closed"))
    graph.add_node("merge_questions", merge_questions)
    graph.add_node("open_details", open_details)
    graph.add_node("wait_details", wait("details"))
    graph.add_node(
        "read_details", read_details, destinations=(*ESTIMATE.values(), "closed")
    )
    graph.add_node("calculate", calculate)
    graph.add_node("check_overlaps", check_overlaps)
    graph.add_node("open_technical", open_technical)
    graph.add_node("open_commercial", open_commercial)
    graph.add_node("wait_technical", wait("technical"))
    graph.add_node("wait_commercial", wait("commercial"))
    graph.add_node(
        "evaluate", evaluate, destinations=("consolidate", "revise", "closed")
    )
    graph.add_node(
        "revise", revise, destinations=(*ESTIMATE.values(), "calculate", "closed")
    )
    graph.add_node(
        "consolidate", consolidate, destinations=("open_proposal", "revise", "closed")
    )
    graph.add_node("open_proposal", open_proposal)
    graph.add_node("wait_proposal", wait("proposal"))
    graph.add_node(
        "read_decision", read_decision, destinations=("contracted", "revise", "closed")
    )
    graph.add_node("contracted", contracted)
    graph.add_node("closed", closed)

    graph.add_edge(START, "triage")
    for service in SPECIALISTS:
        graph.add_node(ASK[service], ask(service))
        graph.add_node(ESTIMATE[service], estimate(service))
        # One edge for each specialist. An edge from the list of all of them would wait
        # forever for the ones that have nothing to do in this request.
        graph.add_edge(ASK[service], "merge_questions")
        graph.add_edge(ESTIMATE[service], "calculate")
    graph.add_edge("merge_questions", "open_details")
    graph.add_edge("open_details", "wait_details")
    graph.add_edge("wait_details", "read_details")
    graph.add_edge("calculate", "check_overlaps")
    # One after the other: if one failed while the other was creating its interview, that
    # one would be created again. The people still answer at the same time.
    graph.add_edge("check_overlaps", "open_technical")
    graph.add_edge("open_technical", "open_commercial")
    graph.add_edge("open_commercial", "wait_technical")
    graph.add_edge("open_commercial", "wait_commercial")
    # Here one edge waits for both: one approval is not enough.
    graph.add_edge(["wait_technical", "wait_commercial"], "evaluate")
    graph.add_edge("open_proposal", "wait_proposal")
    graph.add_edge("wait_proposal", "read_decision")
    graph.add_edge("contracted", END)
    graph.add_edge("closed", END)
    return graph.compile(checkpointer=checkpointer)


def _key(kind: str, state: State) -> str:
    """An answer is only valid for the version that the person saw."""
    return kind if kind == "details" else f"{kind}-v{state['version']}"


def _affected(
    feedback: dict[str, Any], change: Change, scope: list[str], old_scope: list[str]
) -> list[str]:
    """Who has to work because of one comment."""
    named = {*change.affected, *(p.service for p in change.add)}
    if found := [s for s in scope if s in named]:
        return found
    if marked := [s for s in scope if s in feedback["services"]]:
        return marked
    # Nobody knows what it affects: check everything, unless a service just went out.
    return scope if scope == old_scope else []


def _no_answer(result: dict[str, Any], who: str) -> str:
    """Why an interview ended without the answers of the person."""
    if result["status"] == "canceled":
        return f"{who} did not answer: the interview was canceled."
    return f"{who} did not answer in time."


def _close(reason: str, log: list[str] | None = None) -> Command:
    return Command(
        goto="closed", update={"outcome": {"reason": reason}, "log": log or []}
    )


def _finish(status: Literal["contracted", "closed"], state: State) -> dict[str, Any]:
    reason = state["outcome"]["reason"]
    return {"outcome": {"status": status, "reason": reason}, "log": [reason]}


def _only_about_the_payment(refused: InterviewRefused) -> bool:
    """The workspace has no payments, or no Stripe account. Nothing was created."""
    problems = refused.payload.get("problems") or []
    return bool(problems) and all(p.get("path") == "payment" for p in problems)


def _in_scope(state: State) -> dict[str, dict]:
    return {s: state["estimates"][s] for s in state["scope"]}


def _names(services: list[str]) -> str:
    return ", ".join(SERVICES[s].lower() for s in services)


async def _save_photos(files: list[dict], folder: Path, topic: str) -> list[str]:
    paths = [folder / f"{topic}_{i}.jpg" for i in range(len(files))]
    saved = await asyncio.gather(
        *(photos.save(f["url"], path) for f, path in zip(files, paths, strict=True))
    )
    return [str(path) for path, ok in zip(paths, saved, strict=True) if ok]
