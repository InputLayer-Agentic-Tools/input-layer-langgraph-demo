import asyncio
import io

import pytest
from fakes import LIGHTING_WITHOUT_SPOTS
from PIL import Image

from app import photos
from app.agents import Change, Extra, Part, Problem, Question, Questions
from app.inputlayer import RateLimited
from app.interviews import ACCEPT, ADJUST, APPROVE, CHANGE, DECLINE, NOT_ACCEPT, REJECT
from app.view import view

JOHN = {
    "name": "John Smith",
    "email": "john@example.com",
    "location": "Oslo",
    "description": "A small leak under the sink. The paint of the ceiling is peeling.",
}
ALL = ("plumbing", "electrical", "painting")
TECHNICAL = {"scope_ok": True, "hours_ok": True, "visit": False, "dependency": False}
PAINT = Part(service="painting", work="Paint the walls.")
COMMERCIAL = {"prices_ok": True, "duplicates": False, "terms_ok": True}


class Quote:
    """One request, and what each person answers. Each step can use a new process."""

    def __init__(self, new_process, inputlayer):
        self.new_process, self.inputlayer = new_process, inputlayer
        self.id = ""

    async def start(self) -> None:
        async with self.new_process() as runner:
            self.id = runner.start(JOHN)
            await asyncio.gather(*runner._tasks)

    async def check(self) -> None:
        async with self.new_process() as runner:
            await runner.check(self.id)

    async def values(self) -> dict:
        async with self.new_process() as runner:
            return (await runner.state(self.id)).values

    async def waiting_for(self) -> set[str]:
        async with self.new_process() as runner:
            state = await runner.state(self.id)
            return {p.value["key"] for p in state.interrupts}

    async def interview(self, key: str) -> int:
        async with self.new_process() as runner:
            state = await runner.state(self.id)
            return next(
                p.value["id"] for p in state.interrupts if p.value["key"] == key
            )

    async def answer(self, key: str, **answers) -> None:
        self.inputlayer.answer(await self.interview(key), **answers)
        await self.check()

    async def details(self, wanted=ALL, proposed=ALL, **more) -> None:
        answers = {"area_m2": 6, "home_type": "House"}
        for service in proposed:
            if len(proposed) > 1:
                answers[f"include_{service}"] = service in wanted
        for label, q in self.inputlayer.questions(
            await self.interview("details")
        ).items():
            if q.get("required") and label.split("_")[0] in wanted:
                answers[label] = {"YN": True, "NUM": 4, "ST": "text"}[q["type"]]
        await self.answer("details", **answers | more)

    async def approve(self, version: int = 1) -> None:
        await self.answer(f"technical-v{version}", decision=APPROVE, **TECHNICAL)
        await self.answer(f"commercial-v{version}", decision=APPROVE, **COMMERCIAL)


@pytest.fixture
def quote(new_process, inputlayer) -> Quote:
    return Quote(new_process, inputlayer)


async def test_everybody_approves_and_the_customer_pays(quote, inputlayer, agents):
    await quote.start()
    assert await quote.waiting_for() == {"details"}
    await quote.details()
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}
    await quote.approve()
    assert await quote.waiting_for() == {"proposal-v1"}

    values = await quote.values()
    assert values["quote"] == {
        "subtotals": {
            "plumbing": "360.00",
            "electrical": "800.00",
            "painting": "660.00",
        },
        "total": "1820.00",
        "deposit": "910.00",
        "balance": "910.00",
    }
    await quote.answer("proposal-v1", decision=ACCEPT)

    outcome = (await quote.values())["outcome"]
    assert outcome["status"] == "contracted"
    assert "$910" in outcome["reason"]
    assert "test payment" in outcome["reason"]
    assert len(inputlayer.created) == 4
    assert all(i["finished"] for i in inputlayer.interviews.values())
    assert {c["client_reference"] for c in inputlayer.created} == {quote.id}
    assert max(agents.calls.values()) == 1


async def test_the_proposal_waits_for_both_reviewers_in_any_order(quote, inputlayer):
    await quote.start()
    await quote.details()
    await quote.answer("commercial-v1", decision=APPROVE, **COMMERCIAL)
    await quote.check()
    assert await quote.waiting_for() == {"technical-v1"}
    assert len(inputlayer.created) == 3
    await quote.answer("technical-v1", decision=APPROVE, **TECHNICAL)
    assert await quote.waiting_for() == {"proposal-v1"}


async def test_two_answers_at_the_same_time(quote, new_process, inputlayer):
    await quote.start()
    await quote.details()
    inputlayer.answer(
        await quote.interview("technical-v1"), decision=APPROVE, **TECHNICAL
    )
    inputlayer.answer(
        await quote.interview("commercial-v1"), decision=APPROVE, **COMMERCIAL
    )
    async with new_process() as runner:
        await asyncio.gather(*(runner.check(quote.id) for _ in range(4)))
    assert await quote.waiting_for() == {"proposal-v1"}
    assert len(inputlayer.created) == 4


async def test_the_customer_leaves_a_service_out(quote, agents):
    await quote.start()
    await quote.details(wanted=("plumbing", "electrical"))
    await quote.approve()
    values = await quote.values()
    assert (values["quote"]["total"], values["quote"]["deposit"]) == (
        "1160.00",
        "580.00",
    )
    assert agents.calls["estimate painting"] == 0


async def test_only_one_service(quote, agents, inputlayer):
    agents.services = ["painting"]
    await quote.start()
    questions = inputlayer.questions(101)
    assert "include_painting" not in questions
    assert "show_if" not in questions["painting_1"]
    await quote.details(wanted=("painting",), proposed=("painting",))
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}
    assert agents.calls["estimate plumbing"] == 0
    # There is only one service, so nobody has to say which one is affected.
    comment = {"decision": ADJUST, "comment": "<p>Less paint</p>"}
    await quote.answer("technical-v1", **TECHNICAL, **comment)
    await quote.answer("commercial-v1", decision=APPROVE, **COMMERCIAL)
    assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}
    assert agents.contexts[-1][1]["comments"] == ["Less paint"]


async def test_the_plan_of_the_manager_reaches_everybody(quote, agents, inputlayer):
    agents.outside = ["Kitchen <cabinets>"]
    await quote.start()
    understood = inputlayer.questions(101)["understood"]["question"]
    assert "Do the plumbing &lt;well&gt;." in understood
    assert "Kitchen &lt;cabinets&gt;" in understood
    await quote.details()
    _, context, _ = agents.contexts[0]
    assert context["work"]["painting"] == "Do the painting <well>."
    await quote.approve()
    proposal = inputlayer.questions(await quote.interview("proposal-v1"))
    assert any("Kitchen &lt;cabinets" in q["question"] for q in proposal.values())


@pytest.mark.parametrize("wanted", [(), None])
async def test_nothing_to_do(quote, agents, inputlayer, wanted):
    if wanted is None:
        agents.services = []
    await quote.start()
    if wanted == ():
        await quote.details(wanted=())
    assert (await quote.values())["outcome"]["status"] == "closed"
    assert not any(call.startswith("estimate") for call in agents.calls)


async def test_a_photo_reaches_the_right_specialist(quote, agents, monkeypatch):
    async def download(url: str) -> bytes:
        if url.endswith("broken"):
            return b"not a photo"
        buffer = io.BytesIO()
        Image.new("RGB", (4000, 3000)).save(buffer, "PNG")
        return buffer.getvalue()

    monkeypatch.setattr(photos, "_download", download)
    await quote.start()
    files = [
        {"name": "a.png", "type": "image/png", "url": "https://files.example/good"},
        {"name": "b.png", "type": "image/png", "url": "https://files.example/broken"},
    ]
    await quote.details(plumbing_photos=files)
    received = {service: files for service, _, files in agents.contexts}
    assert [path.name for path in received["plumbing"]] == ["plumbing_0.jpg"]
    assert received["electrical"] == []
    with Image.open(received["plumbing"][0]) as photo:
        assert photo.size == (1600, 1200)
    technical = quote.inputlayer.questions(await quote.interview("technical-v1"))
    assert 'src="https://files.example/good"' in technical["photos"]["question"]


async def test_the_spots_are_removed(quote, agents, inputlayer):
    await quote.start()
    await quote.details()
    await quote.answer("technical-v1", decision=APPROVE, **TECHNICAL)
    agents.estimates["electrical"] = LIGHTING_WITHOUT_SPOTS
    await quote.answer(
        "commercial-v1",
        **COMMERCIAL | {"duplicates": True},
        decision=ADJUST,
        comment="<p>John bought the four spots.</p>",
        services=["Electrical work"],
    )
    # The approval of Sarah was for version 1.
    assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}
    values = await quote.values()
    assert (values["quote"]["total"], values["quote"]["deposit"]) == (
        "1520.00",
        "760.00",
    )
    assert agents.calls["estimate electrical"] == 2
    assert agents.calls["estimate plumbing"] == agents.calls["estimate painting"] == 1
    _, context, _ = agents.contexts[-1]
    assert context["comments"] == ["John bought the four spots."]
    assert context["previous_estimate"]["subtotal"] == "800.00"
    request = inputlayer.questions(105)["request"]["question"]
    assert "Michael: John bought the four spots." in request
    await quote.approve(version=2)
    assert await quote.waiting_for() == {"proposal-v2"}


async def test_the_free_comment_reaches_everybody(quote, agents, inputlayer):
    agents.services = ["plumbing", "electrical"]
    agents.extra = Extra(add=[PAINT])
    await quote.start()
    last = inputlayer.created[0]["blocks"][-1]["questions"]
    assert [q["label"] for q in last] == ["general_photos", "general_comment"]
    assert not any(q["required"] for q in last)
    two = ("plumbing", "electrical")
    await quote.details(two, two, general_comment="<p>Paint it &amp; keep the door</p>")
    assert agents.comments[0]["comment"] == "Paint it & keep the door"
    assert {service for service, _, _ in agents.contexts} == set(ALL)
    for _, context, _ in agents.contexts:
        assert context["about_the_room"][-1]["answer"] == "Paint it & keep the door"
        assert context["work"]["painting"] == "Paint the walls."
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}


async def test_a_comment_does_not_bring_back_what_the_customer_declined(quote, agents):
    agents.extra = Extra(add=[PAINT])
    await quote.start()
    await quote.details(wanted=("plumbing",), general_comment="<p>Thanks</p>")
    assert (await quote.values())["scope"] == ["plumbing"]


async def test_without_a_comment_the_manager_is_not_asked(quote, agents):
    await quote.start()
    await quote.details(general_comment="<p> </p>")
    assert agents.calls["comment"] == 0


async def test_a_reviewer_asks_for_a_service_that_is_missing(quote, agents, inputlayer):
    agents.services = ["plumbing", "electrical"]
    await quote.start()
    await quote.details(("plumbing", "electrical"), ("plumbing", "electrical"))
    options = inputlayer.questions(102)["services"]["options"]
    assert "Painting" in options
    # A reviewer cannot take out what the customer wants.
    agents.changes = Change(affected=[], remove=["plumbing"], add=[PAINT])
    await quote.answer(
        "technical-v1",
        **TECHNICAL | {"scope_ok": False},
        decision=ADJUST,
        comment="<p>It needs fresh paint.</p>",
        services=["Plumbing", "Electrical work"],
    )
    await quote.answer("commercial-v1", decision=APPROVE, **COMMERCIAL)
    assert agents.comments[0]["comment"] == "It needs fresh paint."
    assert agents.comments[0]["marked_services"] == ["plumbing", "electrical"]
    assert agents.calls["estimate painting"] == 1
    assert agents.calls["estimate plumbing"] == 1
    assert agents.calls["estimate electrical"] == 1
    _, context, _ = agents.contexts[-1]
    assert context["comments"] == ["It needs fresh paint."]
    assert context["work"]["painting"] == "Paint the walls."
    values = await quote.values()
    assert values["scope"] == list(ALL)
    assert values["quote"]["total"] == "1820.00"
    assert "The manager added painting: Paint the walls." in values["log"]
    assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}


async def test_two_comments_go_to_different_specialists(quote, agents):
    await quote.start()
    await quote.details()
    for key, checks, name in (
        ("technical-v1", TECHNICAL, "Plumbing"),
        ("commercial-v1", COMMERCIAL, "Painting"),
    ):
        why = {"comment": f"About {name}", "services": [name]}
        await quote.answer(key, decision=ADJUST, **checks, **why)
    comments = {s: c.get("comments") for s, c, _ in agents.contexts[3:]}
    assert comments == {"plumbing": ["About Plumbing"], "painting": ["About Painting"]}


async def test_a_rejection_wins_over_a_change(quote, inputlayer):
    await quote.start()
    await quote.details()
    why = {"comment": "<p>No</p>", "services": ["Painting"]}
    await quote.answer("technical-v1", decision=ADJUST, **TECHNICAL, **why)
    await quote.answer("commercial-v1", decision=REJECT, **COMMERCIAL, **why)
    outcome = (await quote.values())["outcome"]
    assert outcome == {"status": "closed", "reason": "Michael rejected it: No"}
    assert len(inputlayer.created) == 3


@pytest.mark.parametrize("times", [1, 3])
async def test_services_that_do_not_fit_go_back_to_review(quote, agents, times):
    problem = Problem(services=["painting"], problem="Nobody closes the old holes.")
    agents.problems = [problem] * times
    await quote.start()
    await quote.details()
    for version in range(1, times + 1):
        await quote.approve(version)
    if times == 1:
        assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}
        assert agents.calls["estimate painting"] == 2
        await quote.approve(2)
        assert await quote.waiting_for() == {"proposal-v2"}
    else:
        outcome = (await quote.values())["outcome"]
        assert outcome["status"] == "closed"
        assert "old holes" in outcome["reason"]


async def test_the_technical_answers_become_conditions(quote, inputlayer):
    await quote.start()
    await quote.details()
    await quote.answer(
        "technical-v1",
        decision=APPROVE,
        **TECHNICAL | {"visit": True, "dependency": True},
        dependency_how="<p>Paint after the leak is fixed.</p>",
    )
    await quote.answer("commercial-v1", decision=APPROVE, **COMMERCIAL)
    schedule = inputlayer.questions(104)["part_5"]["question"]
    assert "after a visit" in schedule
    assert "Paint after the leak is fixed." in schedule
    assert "The ceiling has to be dry." in schedule


@pytest.mark.parametrize(
    ("change", "waiting", "total"),
    [
        (Change(affected=["electrical"], remove=[], add=[]), "2", "1520.00"),
        (Change(affected=[], remove=["painting"], add=[]), "2", "1160.00"),
        (Change(affected=[], remove=[], add=[]), "2", "1520.00"),
        (Change(affected=[], remove=list(ALL), add=[]), None, None),
    ],
    ids=["one service", "removes a service", "unclear", "removes everything"],
)
async def test_the_customer_wants_a_change(quote, agents, change, waiting, total):
    await quote.start()
    await quote.details()
    await quote.approve()
    agents.changes = change
    if not change.remove:
        agents.estimates["electrical"] = LIGHTING_WITHOUT_SPOTS
    await quote.answer(
        "proposal-v1", decision=NOT_ACCEPT, next=CHANGE, change="<p>Please</p>"
    )
    if waiting is None:
        assert (await quote.values())["outcome"]["status"] == "closed"
        return
    assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}
    assert (await quote.values())["quote"]["total"] == total


async def test_the_unit_of_the_size_reaches_the_specialists(quote, agents):
    await quote.start()
    await quote.details()
    for _, context, _ in agents.contexts:
        assert context["about_the_room"][0]["answer"] == "6 m²"


async def test_no_dependency_is_not_a_condition(quote, inputlayer):
    await quote.start()
    await quote.details()
    assert "dependency_how" in inputlayer.questions(
        await quote.interview("technical-v1")
    )
    await quote.approve()
    plan = (await quote.values())["plan"]
    assert plan["conditions"] == ["The ceiling has to be dry."]


async def test_approving_what_is_wrong_needs_a_reason(quote, inputlayer):
    await quote.start()
    await quote.details()
    await quote.answer("technical-v1", decision=APPROVE, **TECHNICAL)
    contradiction = COMMERCIAL | {"decision": APPROVE, "duplicates": True}
    review = await quote.interview("commercial-v1")
    with pytest.raises(AssertionError, match="duplicates_why has no answer"):
        inputlayer.answer(review, **contradiction)
    with pytest.raises(AssertionError, match="prices_ok_why is hidden"):
        inputlayer.answer(review, **contradiction, prices_ok_why="x")
    why = "<p>John keeps his rollers as spares.</p>"
    await quote.answer("commercial-v1", **contradiction, duplicates_why=why)
    assert await quote.waiting_for() == {"proposal-v1"}
    log = (await quote.values())["log"]
    assert "Michael: approve. John keeps his rollers as spares." in log


async def test_an_old_proposal_is_never_shown_for_a_new_version(quote, agents):
    await quote.start()
    await quote.details(wanted=("plumbing",))
    await quote.approve()
    agents.changes = Change(affected=[], remove=[], add=[PAINT])
    agents.errors = [("estimate painting", RuntimeError("503"))]
    await quote.answer(
        "proposal-v1", decision=NOT_ACCEPT, next=CHANGE, change="Paint it too"
    )
    for _ in range(2):  # while the painter works, and while the reviewers think
        async with quote.new_process() as runner:
            page = view(await runner.history(quote.id), running=False, failure=None)
        assert page["version"] == 2
        assert page["proposal"] is None
        await quote.check()


async def test_a_service_named_in_the_wrong_list_is_not_ignored(quote, agents):
    await quote.start()
    await quote.details(wanted=("plumbing",))
    await quote.approve()
    agents.changes = Change(affected=["painting"], remove=[], add=[])
    await quote.answer("proposal-v1", decision=NOT_ACCEPT, next=CHANGE, change="Paint")
    assert agents.calls["estimate plumbing"] == 2
    assert agents.contexts[-1][1]["comments"] == ["Paint"]


async def test_a_problem_without_a_service_still_goes_back(quote, agents):
    agents.problems = [Problem(services=[], problem="Nobody closes the old holes.")]
    await quote.start()
    await quote.details()
    await quote.approve()
    assert await quote.waiting_for() == {"technical-v2", "commercial-v2"}


async def test_an_empty_question_of_a_model_is_left_out(quote, agents, monkeypatch):
    async def questions(service: str, request: dict, work: dict) -> Questions:
        empty = Question(question=" ", type="ST", options=[], known_answer="")
        return Questions(questions=[empty])

    monkeypatch.setattr(agents, "questions", questions)
    await quote.start()
    assert await quote.waiting_for() == {"details"}


async def test_the_customer_adds_a_service(quote, agents):
    await quote.start()
    await quote.details(wanted=("plumbing",))
    await quote.approve()
    agents.changes = Change(affected=[], remove=[], add=[PAINT])
    await quote.answer(
        "proposal-v1", decision=NOT_ACCEPT, next=CHANGE, change="Paint it too"
    )
    assert (await quote.values())["quote"]["total"] == "1020.00"


async def test_the_customer_declines(quote):
    await quote.start()
    await quote.details()
    await quote.approve()
    await quote.answer(
        "proposal-v1", decision=NOT_ACCEPT, next=DECLINE, reason="Too late"
    )
    outcome = (await quote.values())["outcome"]
    assert outcome == {"status": "closed", "reason": "The customer declined. Too late"}


@pytest.mark.parametrize("key", ["details", "commercial-v1", "proposal-v1"])
@pytest.mark.parametrize(
    "status, reason",
    [("expired", "in time"), ("canceled", "the interview was canceled")],
)
async def test_silence_is_never_an_approval(quote, key, status, reason):
    await quote.start()
    if key != "details":
        await quote.details()
        await quote.answer("technical-v1", decision=APPROVE, **TECHNICAL)
    if key == "proposal-v1":
        await quote.answer("commercial-v1", decision=APPROVE, **COMMERCIAL)
    await quote.answer(key, status=status)
    async with quote.new_process() as runner:
        history = await runner.history(quote.id)
    page = view(history, running=False, failure=None)
    assert page["status"] == "closed"
    assert reason in page["headline"]
    assert {m["key"]: m["status"] for m in page["inbox"]}[key] == status


async def test_the_payment_screen_in_test_mode(quote, inputlayer):
    await quote.start()
    await quote.details()
    await quote.approve()
    assert inputlayer.created[3]["payment"] == {
        "description": "Proposal no. 1042, deposit of 50%",
        "currency": "USD",
        "amount": 910.0,
        "allow_pay_later": False,
        "show_if": {"label": "decision", "value": ACCEPT},
    }
    assert "4242" in inputlayer.questions(104)["deposit"]["question"]
    await quote.answer("proposal-v1", decision=ACCEPT)
    outcome = (await quote.values())["outcome"]
    assert outcome["reason"] == "Deposit of $910 confirmed (test payment)."


@pytest.mark.parametrize("case", ["switched off", "no payments", "real money"])
async def test_a_message_takes_the_place_of_the_payment_screen(
    quote, inputlayer, monkeypatch, case
):
    if case == "switched off":
        monkeypatch.setenv("SANDBOX_PAYMENT", "false")
    inputlayer.accepts_payment = case != "no payments"
    inputlayer.test_payment = case != "real money"
    await quote.start()
    await quote.details()
    await quote.approve()
    # Only a real payment costs one more interview, and nobody gets its link.
    assert len(inputlayer.created) == (5 if case == "real money" else 4)
    assert "payment" not in inputlayer.created[-1]
    shown = await quote.interview("proposal-v1")
    assert shown == 100 + len(inputlayer.created)
    deposit = inputlayer.questions(shown)["deposit"]["question"]
    assert "no card is needed" in deposit
    # Who switched it off does not have to hear about Stripe.
    notice = "as soon as you connect a Stripe account"
    assert (notice in deposit) == (case != "switched off")
    log = " ".join((await quote.values())["log"])
    assert (notice in log) == (case != "switched off")
    await quote.answer("proposal-v1", decision=ACCEPT)
    outcome = (await quote.values())["outcome"]
    assert outcome["reason"] == "Deposit of $910 confirmed (demonstration payment)."


async def test_goes_on_from_the_step_that_failed(
    quote, agents, inputlayer, new_process
):
    agents.errors = [("estimate painting", RuntimeError("503"))]
    await quote.start()
    await quote.details()
    assert inputlayer.interviews[101]["finished"]  # the answers are in the database
    assert await quote.waiting_for() == set()
    await quote.check()
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}
    assert agents.calls["estimate painting"] == 2
    assert agents.calls["estimate plumbing"] == 1
    assert len(inputlayer.created) == 3


async def test_a_refused_interview_does_not_repeat_the_other_one(quote, inputlayer):
    limit = {"error": "monthly_limit_reached"}
    await quote.start()
    inputlayer.refusals = [limit]
    await quote.details()
    assert len(inputlayer.created) == 1
    await quote.check()
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}
    assert len(inputlayer.created) == 3


async def test_a_failure_in_one_review_does_not_create_the_other_twice(
    quote, inputlayer, monkeypatch
):
    """A slow creation, cancelled halfway, would leave an interview that nobody knows."""
    handle = inputlayer._handle

    async def slow(request):
        response = handle(request)
        if inputlayer.calls[-1] == "create":
            await asyncio.sleep(0.1)
        return response

    monkeypatch.setattr(inputlayer, "_handle", slow)
    await quote.start()
    read = inputlayer._get
    calls = []

    def fails_for_the_review(id: int) -> dict:
        calls.append(id)
        # The claim, the details with the photos, and then the links for the review.
        return {"error": "busy"} if len(calls) == 3 else read(id)

    monkeypatch.setattr(inputlayer, "_get", fails_for_the_review)
    await quote.details()
    await quote.check()
    assert await quote.waiting_for() == {"technical-v1", "commercial-v1"}
    assert len(inputlayer.created) == 3


async def test_the_limit_of_requests_is_respected_with_the_page_open(
    new_process, inputlayer, monkeypatch
):
    async with new_process() as runner:
        request = runner.start(JOHN)
        await asyncio.gather(*runner._tasks)

        async def busy(_):
            raise RateLimited(300)

        monkeypatch.setattr(runner.inputlayer, "claim", busy)
        await runner._check_quietly(request)
        checks = []
        monkeypatch.setattr(runner, "_check_quietly", checks.append)
        runner.opened(request, now=True)
        polling = asyncio.create_task(runner.poll())
        await asyncio.sleep(0.05)
        polling.cancel()
        assert checks == []


async def test_stops_after_a_refusal_until_somebody_retries(
    new_process, inputlayer, agents
):
    inputlayer.refusals = [{"error": "monthly_limit_reached"}]
    async with new_process() as runner:
        request = runner.start(JOHN)
        await asyncio.gather(*runner._tasks)
        await runner.check(request)
        assert inputlayer.calls == ["create"]
        assert "monthly_limit_reached" in runner.failures[request][1]
        runner.retry(request)
        await asyncio.gather(*runner._tasks)
        assert request not in runner.failures
        assert inputlayer.calls == ["create", "create"]


async def test_gives_up_after_three_failures(new_process, agents):
    agents.errors = [("triage", RuntimeError("503"))] * 9
    async with new_process() as runner:
        request = runner.start(JOHN)
        await asyncio.gather(*runner._tasks)
        for _ in range(5):
            await runner.check(request)
        assert agents.calls["triage"] == 3


async def test_the_webhook_resumes_the_right_request(new_process, inputlayer):
    async with new_process() as runner:
        requests = [runner.start(JOHN), runner.start(JOHN)]
        await asyncio.gather(*runner._tasks)
        assert list(runner.requests.values()) == [1042, 1043]
        states = {r: await runner.state(r) for r in requests}
        second = states[requests[1]].interrupts[0].value["id"]
        inputlayer.answer(second, status="expired")
        await runner.resume(second)
        await runner.resume(999)
        assert not (await runner.state(requests[0])).values.get("outcome")
        assert (await runner.state(requests[1])).values["outcome"]["status"] == "closed"
