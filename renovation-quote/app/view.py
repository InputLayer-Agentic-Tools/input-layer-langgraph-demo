"""What the page shows about a request, from the state of the graph."""

from typing import Any

from langgraph.types import StateSnapshot

from app.interviews import plain
from app.proposal import parts, render
from app.state import REVIEWERS, SPECIALISTS

# The nodes that a new version runs again. Until then, they are not done for it.
EACH_VERSION = {
    "calculate",
    "check_overlaps",
    "open_technical",
    "open_commercial",
    "wait_technical",
    "wait_commercial",
    "evaluate",
    "consolidate",
    "open_proposal",
    "wait_proposal",
    "read_decision",
}
# Between the click and the first state in the database.
STARTING = {
    "number": None,
    "version": 0,
    "request": None,
    "status": "running",
    "headline": "The agents are working.",
    "failure": None,
    "nodes": {"triage": "running"},
    "inbox": [],
    "proposal": None,
    "log": [],
}
NOT_YET = {
    "technical": "Technical review",
    "commercial": "Commercial review",
    "customer": "Proposal and deposit",
}


def view(
    history: list[StateSnapshot], running: bool, failure: str | None
) -> dict[str, Any]:
    """`history` comes from LangGraph, with the newest state first."""
    if not history:
        return STARTING
    now = history[0]
    values = dict(now.values)
    # While Michael thinks, the answer of Sarah is saved in her branch, and only enters the
    # state when both are ready.
    for task in now.tasks:
        if task.result:
            values["results"] = values.get("results", {}) | task.result.get(
                "results", {}
            )
    waiting = {pause.value["key"] for pause in now.interrupts}
    outcome = values.get("outcome") if not now.next else None
    status = (
        "failed"
        if failure
        else outcome["status"]
        if outcome
        else "running"
        if running or not waiting
        else "waiting"
    )
    return {
        "number": values.get("number"),
        "version": values.get("version", 0),
        "request": values.get("request"),
        "status": status,
        "headline": "This request stopped."
        if failure
        else _headline(values, waiting, outcome),
        "failure": failure,
        "nodes": _nodes(history, values, waiting, failure),
        "inbox": _inbox(values, waiting, outcome),
        "proposal": render("\n\n".join(parts(values))) if values.get("plan") else None,
        "log": values.get("log", []),
    }


def _headline(values: dict, waiting: set[str], outcome: dict | None) -> str:
    if outcome:
        return outcome["reason"]
    if not waiting:
        return "The agents are working."
    names = [_person(key, values) for key in sorted(waiting, reverse=True)]
    answered = [
        name
        for kind, name in REVIEWERS.items()
        if len(waiting) == 1
        and f"{kind}-v{values.get('version')}" in values.get("results", {})
        and next(iter(waiting)).startswith(tuple(REVIEWERS))
    ]
    text = f"Waiting for {' and '.join(names)}."
    if answered:
        text = f"{answered[0]} answered. {text} The proposal is blocked until then."
    return text


def _nodes(
    history: list[StateSnapshot], values: dict, waiting: set[str], failure: str | None
) -> dict[str, str]:
    nodes: dict[str, str] = {}
    for state in reversed(history[1:]):
        if "revise" in state.next:
            nodes = {n: s for n, s in nodes.items() if n not in EACH_VERSION}
        nodes |= dict.fromkeys(state.next, "done")
    for task in history[0].tasks:
        if task.interrupts:
            nodes[task.name] = "waiting"
        elif task.result is not None:
            nodes[task.name] = "done"
        else:
            nodes[task.name] = "failed" if failure else "running"
    for service, name in SPECIALISTS.items():
        if "proposed" in values and service not in values["proposed"]:
            nodes[f"ask_{name}"] = "out"
        if "scope" in values and service not in values["scope"]:
            nodes[f"estimate_{name}"] = "out"
    return nodes


def _inbox(
    values: dict, waiting: set[str], outcome: dict | None
) -> list[dict[str, Any]]:
    """Every message, and a line for each one that is still to come."""
    rows = []
    for key, interview in values.get("interviews", {}).items():
        result = values.get("results", {}).get(key)
        status = "answered" if result else "pending"
        if result and result["status"] != "completed":
            status = result["status"]  # expired or canceled
        rows.append(
            {
                "key": key,
                "to": _person(key, values),
                "subject": interview["subject"],
                "message": interview["message"],
                "status": status,
                "url": interview["url"] if key in waiting else None,
                "answers": [_answer(a) for a in result["answers"]] if result else [],
            }
        )
    if not outcome:
        sent = {key.split("-")[0] for key in values.get("interviews", {})}
        for kind, subject in NOT_YET.items():
            if (kind if kind != "customer" else "proposal") not in sent:
                name = REVIEWERS.get(kind) or _customer(values)
                rows.append({"to": name, "subject": subject, "status": "not sent"})
    return rows


def _answer(answer: dict[str, Any]) -> dict[str, str]:
    """The link of InputLayer does not show what was sent, so the page does."""
    text = plain(answer["text"]) if answer["type"] == "LT" else answer["text"]
    return {"question": plain(answer["question"]), "answer": text}


def _person(key: str, values: dict) -> str:
    return REVIEWERS.get(key.split("-")[0]) or _customer(values)


def _customer(values: dict) -> str:
    return values["request"]["name"].split()[0] if values.get("request") else "Customer"
