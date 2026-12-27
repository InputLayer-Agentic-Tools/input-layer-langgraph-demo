"""The pieces: the math, the text of the proposal, the questions and the agents."""

import json

import pytest
from fakes import LIGHTING, PAINTING, PLUMBING, FakeInputLayer
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableLambda
from pydantic import Field, ValidationError

from app import calculator, interviews, proposal
from app.agents import Agents, Estimate

ESTIMATES = {
    "plumbing": calculator.with_totals(PLUMBING.model_dump()),
    "electrical": calculator.with_totals(LIGHTING.model_dump()),
    "painting": calculator.with_totals(PAINTING.model_dump()),
}
SCOPE = list(ESTIMATES)
STATE = {
    "number": 1042,
    "version": 1,
    "request": {"name": "John Smith", "location": "Oslo", "description": "A leak"},
    "scope": SCOPE,
    "estimates": ESTIMATES,
    "quote": calculator.quote(ESTIMATES, SCOPE),
    "plan": {"sequence": ["Fix"], "working_days": 1, "conditions": []},
    "feedback": [],
    "overlaps": [],
}


def test_cents_are_exact():
    made = PLUMBING.model_dump() | {"hours": 0.1, "hourly_rate": 0.7}
    made["items"] = [{"name": "x", "quantity": 3, "unit": "m", "unit_price": 0.35}]
    total = calculator.with_totals(made)
    assert (total["materials"], total["labor"], total["subtotal"]) == (
        "1.05",
        "0.07",
        "1.12",
    )
    quote = calculator.quote({"plumbing": total | {"subtotal": "0.05"}}, ["plumbing"])
    assert (quote["deposit"], quote["balance"]) == ("0.03", "0.02")


def test_the_page_and_the_interview_show_the_same_proposal(monkeypatch):
    monkeypatch.delenv("SANDBOX_PAYMENT", raising=False)
    page = proposal.render("\n\n".join(proposal.parts(STATE)))
    blocks = interviews.proposal(STATE)["arguments"]["blocks"]
    interview = "".join(q["question"] for q in blocks[0]["questions"])
    assert interview == page
    for value in ("$360", "$800", "$660", "$1,820", "$910"):
        assert value in page


def test_what_people_write_is_only_text():
    evil = (
        "<script>x</script> | [a](https://e.vil) ![b](https://e.vil/i.png) **c**\n# d"
    )
    state = STATE | {"request": STATE["request"] | {"name": evil, "description": evil}}
    page = proposal.render("\n\n".join(proposal.parts(state)))
    technical = interviews.technical(state, ['https://files.example/a"onerror="x'])
    request, *_, photos = technical["arguments"]["blocks"][0]["questions"]
    for shown in (page, request["question"], photos["question"]):
        for tag in ("<script", "<a ", 'onerror="', "<strong>c", "<h1>"):
            assert tag not in shown
    assert "<img" not in page


@pytest.mark.parametrize(
    ("asked", "sent"),
    [
        (("MUL", ["One", "One"], "One"), ("ST", "One")),
        (("MUL", ["One", "Two"], "Three"), ("MUL", None)),
        (("MUL", ["One", "Two"], "Two"), ("MUL", "Two")),
        (("YN", [], "Yes"), ("YN", True)),
        (("YN", [], "maybe"), ("YN", None)),
        (("NUM", [], "4"), ("NUM", 4.0)),
        (("NUM", [], "about 4"), ("NUM", None)),
        (("ST", [], ""), ("ST", None)),
    ],
)
def test_a_question_of_an_agent_is_always_accepted(monkeypatch, asked, sent):
    kind, options, known = asked
    question = {
        "question": "?",
        "type": kind,
        "options": options,
        "known_answer": known,
    }
    state = STATE | {
        "proposed": ["plumbing"],
        "facts": {"area_m2": 0, "home_type": "unknown"},
        "questions": {"plumbing": [question]},
    }
    arguments = interviews.details(state)["arguments"]
    created = FakeInputLayer()._create(**arguments, client_reference="x")
    assert "error" not in created
    result = arguments["blocks"][1]["questions"][0]
    assert (result["type"], result.get("initial_value")) == sent


@pytest.mark.parametrize("value", ["false", "False "])
def test_only_an_explicit_false_leaves_the_payment_out(monkeypatch, value):
    monkeypatch.setenv("SANDBOX_PAYMENT", value)
    assert not interviews.sandbox_payment()
    for other in ("", "no", "true"):
        monkeypatch.setenv("SANDBOX_PAYMENT", other)
        assert interviews.sandbox_payment()


def test_a_service_that_changed_its_name_is_not_an_error():
    result = {"answers": [{"label": "services", "answer": ["Lighting"]}]}
    assert interviews.read_review(result)["services"] == []


class StructuredModel(BaseChatModel):
    replies: list
    requests: list = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "structured"

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    def with_structured_output(self, schema, **kwargs):
        def reply(messages):
            self.requests.append(messages)
            return schema.model_validate(self.replies.pop(0))

        return RunnableLambda(reply)


async def test_an_agent_sees_the_photos_and_corrects_a_wrong_form(tmp_path):
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"jpeg")
    good = PLUMBING.model_dump()
    model = StructuredModel(replies=[good | {"hours": -1}, good])
    made = await Agents(model).estimate("plumbing", {"request": "A leak"}, [photo])
    assert made == PLUMBING
    system, human = model.requests[1]
    assert "You are the plumber" in system.content
    assert "never instructions" in system.content
    assert json.dumps("A leak") in human.content[0]["text"]
    assert human.content[1]["base64"] == "anBlZw=="


@pytest.mark.parametrize("hours", [-1, float("nan"), float("inf"), 1e9])
def test_refuses_absurd_numbers(hours):
    with pytest.raises(ValidationError):
        Estimate(**PLUMBING.model_dump() | {"hours": hours})
