"""Scripted agents and a fake InputLayer: the tests need no key and cost nothing."""

import json
import re
from collections import Counter
from typing import Any

import httpx

from app.agents import (
    Change,
    Estimate,
    Extra,
    FinalCheck,
    Overlaps,
    Part,
    Problem,
    Question,
    Questions,
    Repeated,
    Triage,
)
from app.inputlayer import InputLayerClient


def item(name: str, quantity: float, unit: str, price: float) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "unit": unit, "unit_price": price}


def estimate(items: list[dict], hours: float, rate: float, **more: Any) -> Estimate:
    empty = {"assumptions": [], "exclusions": [], "to_confirm": []}
    return Estimate(
        description="The work.",
        items=items,
        hours=hours,
        hourly_rate=rate,
        **(empty | more),
    )


PLUMBING = estimate(
    [item("Siphon", 1, "unit", 80), item("Sealing kit", 2, "kits", 20)],
    3,
    80,
    assumptions=["The leak comes from the siphon."],
    exclusions=["Repairs of the cabinet."],
)
SPOTS = item("LED spot", 4, "units", 75)
KIT = item("Installation kit", 1, "kit", 50)
LIGHTING = estimate([SPOTS, KIT], 5, 90)
LIGHTING_WITHOUT_SPOTS = estimate([KIT], 5, 90)
PAINTING = estimate([item("Paint", 4, "L", 30), item("Kit", 1, "kit", 60)], 8, 60)


class FakeAgents:
    """Answers with the numbers of the example, and counts the calls."""

    def __init__(self):
        self.services = ["plumbing", "electrical", "painting"]
        self.estimates = {
            "plumbing": PLUMBING,
            "electrical": LIGHTING,
            "painting": PAINTING,
        }
        self.outside: list[str] = []
        self.comments: list[dict] = []
        self.extra = Extra(add=[])
        self.changes = Change(affected=[], remove=[], add=[])
        self.problems: list[Problem] = []  # one for each final check, then none
        self.errors: list[tuple[str, Exception]] = []  # the next call that fails
        self.calls: Counter[str] = Counter()
        self.contexts: list[tuple[str, dict, list]] = []

    def _called(self, name: str) -> None:
        self.calls[name] += 1
        for error in self.errors:
            if error[0] == name:
                self.errors.remove(error)
                raise error[1]

    async def triage(self, request: dict) -> Triage:
        self._called("triage")
        parts = [Part(service=s, work=f"Do the {s} <well>.") for s in self.services]
        return Triage(parts=parts, outside=self.outside, area_m2=6, home_type="unknown")

    async def questions(self, service: str, request: dict, work: dict) -> Questions:
        self._called(f"ask {service}")
        asked = {"question": "Is it < 5 years old?", "options": []}
        return Questions(
            questions=[
                Question(**asked, type="YN", known_answer="yes"),
                Question(
                    **asked | {"options": ["One"]}, type="MUL", known_answer="One"
                ),
                Question(**asked, type="NUM", known_answer="about 4"),
            ]
        )

    async def repeated(self, questions: dict[str, str]) -> Repeated:
        self._called("repeated")
        return Repeated(ids=["painting_2"])

    async def estimate(self, service: str, context: dict, photos: list) -> Estimate:
        self._called(f"estimate {service}")
        self.contexts.append((service, context, photos))
        return self.estimates[service]

    async def overlaps(self, estimates: dict) -> Overlaps:
        self._called("overlaps")
        return Overlaps(notes=["Painting <after> the leak is fixed."])

    async def comment(self, context: dict) -> Extra:
        self._called("comment")
        self.comments.append(context)
        return self.extra

    async def change(self, context: dict) -> Change:
        self._called("change")
        self.comments.append(context)
        return self.changes

    async def final_check(self, estimates: dict, outside: list) -> FinalCheck:
        self._called("final check")
        return FinalCheck(
            problems=[self.problems.pop(0)] if self.problems else [],
            sequence=["Fix the leak.", "Paint."],
            working_days=3,
            conditions=["The ceiling has to be dry."],
        )


COMMON = {"type", "label", "question", "description", "show_if"}
FIELDS = {
    "MSG": COMMON,
    "ST": COMMON | {"required", "allowLooping", "initial_value"},
    "LT": COMMON | {"required", "allowLooping", "initial_value"},
    "YN": COMMON | {"required", "initial_value"},
    "FILE": COMMON | {"required", "allowLooping"},
    "MUL": COMMON | {"required", "initial_value", "options", "allowMultipleItems"},
    "NUM": COMMON | {"required", "allowLooping", "initial_value", "limInf", "limSup"},
    "DATE": COMMON | {"required", "allowLooping", "initial_value", "limInf", "limSup"},
}


class FakeInputLayer:
    """Answers the MCP tools over HTTP, with the rules of the server."""

    def __init__(self):
        self.created: list[dict] = []
        self.interviews: dict[int, dict] = {}
        self.refusals: list[dict] = []
        self.calls: list[str] = []
        self.test_payment = True
        self.accepts_payment = True

    def client(self) -> InputLayerClient:
        return InputLayerClient(transport=httpx.MockTransport(self._handle))

    def questions(self, interview_id: int) -> dict[str, dict]:
        blocks = self.created[interview_id - 101]["blocks"]
        return {q["label"]: q for block in blocks for q in block["questions"]}

    def answer(
        self, interview_id: int, status: str = "completed", **answers: Any
    ) -> None:
        """Fails when the person could not have sent this, as the interview would."""
        questions = self.questions(interview_id)
        given = {
            label: value if questions[label]["type"] != "MUL" else _as_list(value)
            for label, value in answers.items()
        }
        for label, question in questions.items():
            shown = all(
                _holds(rule, given.get(rule["label"]), questions[rule["label"]])
                for rule in _as_list(question.get("show_if", []))
            )
            assert shown or label not in given, f"{label} is hidden"
            if status == "completed" and shown and question.get("required"):
                assert label in given, f"{label} has no answer"
            if label in given and question["type"] == "MUL":
                assert set(given[label]) <= set(question["options"])
        payment = self.created[interview_id - 101].get("payment")
        accepted = payment and _holds(
            payment["show_if"], given.get("decision"), questions["decision"]
        )
        self.interviews[interview_id] |= {
            "status": status,
            "answers": [
                {
                    "label": label,
                    "type": questions[label]["type"],
                    "question": questions[label]["question"],
                    "answer": value,
                    "text": _text(value),
                }
                for label, value in given.items()
            ],
            "payment": payment
            and {"status": "paid" if accepted else "canceled", "test": True},
        }

    def expire_claim(self, interview_id: int) -> None:
        self.interviews[interview_id]["code"] = None

    def _handle(self, request: httpx.Request) -> httpx.Response:
        params = json.loads(request.content)["params"]
        tool = params["name"].removesuffix("_interview_request")
        self.calls.append(tool)
        content = getattr(self, f"_{tool}")(**params["arguments"])
        result = {"structuredContent": content, "isError": "error" in content}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})

    def _create(self, **arguments: Any) -> dict:
        if self.refusals:
            return self.refusals.pop(0)
        if problems := _problems(arguments):
            listed = [{"path": p.split(":")[0], "issue": p} for p in problems]
            return {"error": "invalid_request", "problems": listed}
        if "payment" in arguments and not self.accepts_payment:
            issue = "This workspace cannot receive payments yet."
            problem = {"path": "payment", "issue": issue, "fix": "Connect Stripe."}
            return {"error": "invalid_request", "problems": [problem]}
        self.created.append(arguments)
        interview_id = 100 + len(self.created)
        self.interviews[interview_id] = {
            "status": "pending",
            "client_reference": arguments["client_reference"],
            "answers": [],
            "payment": None,
            "code": None,
            "attempt": 0,
            "finished": False,
        }
        created = {
            "id": interview_id,
            "interview_url": f"https://form.example/{interview_id}",
        }
        if "payment" in arguments:
            created["payment"] = {
                "status": "awaiting_payment",
                "test": self.test_payment,
            }
        return created

    def _get(self, id: int) -> dict:
        interview = self.interviews[id]
        person = {"payment": interview["payment"]} if interview["payment"] else {}
        return {
            "id": id,
            "status": interview["status"],
            "client_reference": interview["client_reference"],
            "answers": interview["answers"],
            "interviews": [{"respondent": {"name": "?"}, **person}],
        }

    def _claim(self, id: int) -> dict:
        interview = self.interviews[id]
        refused = {"id": id, "claimed": False}
        if interview["status"] not in ("completed", "expired", "canceled"):
            return refused | {"reason": "not_ready"}
        if interview["finished"]:
            return refused | {"reason": "finished"}
        if interview["code"]:
            return refused | {"reason": "already_claimed"}
        interview["attempt"] += 1
        interview["code"] = f"code-{interview['attempt']}"
        return self._get(id) | {"claimed": True, "claim_code": interview["code"]}

    def _finish(self, id: int, claim_code: str) -> dict:
        if self.interviews[id]["code"] != claim_code:
            return {"error": "invalid_claim"}
        self.interviews[id]["finished"] = True
        return {"id": id, "finished": True}

    def _release(self, id: int, claim_code: str) -> dict:
        if self.interviews[id]["code"] != claim_code:
            return {"error": "invalid_claim"}
        self.interviews[id]["code"] = None
        return {"id": id, "released": True}


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else [value]


def _holds(rule: dict, answer: Any, question: dict) -> bool:
    if question["type"] == "MUL":
        return bool(set(answer or []) & set(_as_list(rule["value"])))
    return answer == rule["value"]


def _problems(arguments: dict) -> list[str]:
    """What the server refuses, from its request_validator.rb and its neighbors."""
    problems, asked = [], {}
    top = {"title", "respondent", "blocks", "payment", "language", "client_reference"}
    problems += [f"unknown field {field}" for field in set(arguments) - top]
    for block in arguments["blocks"]:
        for q in block["questions"]:
            label, kind = q["label"], q["type"]
            problems += [f"{label}: {f} not accepted" for f in set(q) - FIELDS[kind]]
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,59}", label) or label in asked:
                problems.append(f"{label}: wrong or repeated label")
            if not q["question"].strip():
                problems.append(f"{label}: empty question")
            options = q.get("options", [])
            if kind == "MUL" and (len(options) < 2 or len(set(options)) < len(options)):
                problems.append(f"{label}: wrong options")
            if "initial_value" in q and not _valid_initial(q):
                problems.append(f"{label}: wrong initial_value")
            problems += _wrong_rules(label, q.get("show_if", []), asked)
            asked[label] = q
    if payment := arguments.get("payment"):
        problems += _wrong_rules("payment", payment["show_if"], asked)
        if not isinstance(payment["amount"], float) or payment["amount"] <= 0:
            problems.append("payment: wrong amount")
    return problems


def _valid_initial(question: dict) -> bool:
    value = question["initial_value"]
    match question["type"]:
        case "YN":
            return isinstance(value, bool)
        case "MUL":
            return value in question["options"]
        case "NUM":
            low, high = question.get("limInf", 0), question.get("limSup", value)
            return isinstance(value, (int, float)) and low <= value <= high
        case _:
            return isinstance(value, str) and bool(value.strip())


def _wrong_rules(label: str, rules: Any, asked: dict) -> list[str]:
    problems = []
    for rule in _as_list(rules):
        gate = asked.get(rule["label"])
        if not gate or gate["type"] not in ("YN", "MUL"):
            problems.append(f"{label}: show_if about an unknown question")
        elif gate["type"] == "MUL" and not set(_as_list(rule["value"])) <= set(
            gate["options"]
        ):
            problems.append(f"{label}: show_if with a wrong value")
    return problems
