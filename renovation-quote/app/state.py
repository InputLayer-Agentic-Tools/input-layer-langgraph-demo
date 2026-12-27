"""What a quote remembers while people think."""

import operator
from typing import Annotated, Any, TypedDict

SPECIALISTS = {
    "plumbing": "plumber",
    "electrical": "electrician",
    "painting": "painter",
}
# Short names: they are in titles, questions and tables. The work itself is in `work`.
SERVICES = {
    "plumbing": "Plumbing",
    "electrical": "Electrical work",
    "painting": "Painting",
}
REVIEWERS = {"technical": "Sarah", "commercial": "Michael"}


def merge(old: dict, new: dict) -> dict:
    return {**old, **new}


class State(TypedDict, total=False):
    number: int
    request: dict[str, str]  # name, email, location, description
    facts: dict[str, Any]  # what the request already says about the room
    proposed: list[str]  # services found in the request
    work: dict[str, str]  # what the manager expects from each service
    outside: list[str]  # what the project needs and this company does not do
    questions: Annotated[dict[str, list[dict]], merge]  # by service
    # By key: details, technical-v1, commercial-v1, proposal-v1, technical-v2...
    interviews: Annotated[dict[str, dict], merge]
    results: Annotated[dict[str, dict], merge]  # status and answers, by the same key
    answers: dict[str, list[dict]]  # of the customer, by service or "general"
    photos: dict[str, list[str]]  # files, by service or "general"
    scope: list[str]  # services that the customer wants
    version: int
    todo: list[str]  # services to estimate in this version
    feedback: list[dict]  # why there is a new version: from, services, comment
    estimates: Annotated[dict[str, dict], merge]  # by service
    quote: dict[str, Any]  # what the calculator got for this version
    overlaps: list[str]
    returns: int  # how many times the final check sent the quote back
    plan: dict[str, Any]  # sequence, days and conditions
    outcome: dict[str, str]  # status and reason
    log: Annotated[list[str], operator.add]
