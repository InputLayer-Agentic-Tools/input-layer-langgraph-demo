import asyncio
import json

import httpx
import pytest
from langchain.messages import AIMessage

from app.inputlayer import InputLayerClient, InterviewRefused, RateLimited
from app.main import watch
from app.runner import AlreadyClaimed

QUESTION = {"label": "tax_id", "question": "What is your tax ID?", "type": "ST"}
NOTES = {"label": "notes", "question": "Anything else?", "type": "LT"}
ASK = {"title": "Acme", "respondent_name": "Acme", "questions": [QUESTION, NOTES]}
SUPPLIER = {"name": "Acme", "tax_id": "123", "contact_email": "a@b.co"}


def calls(*tools: tuple[str, dict]) -> AIMessage:
    return AIMessage(
        "",
        tool_calls=[
            {"name": name, "args": args, "id": f"call-{i}"}
            for i, (name, args) in enumerate(tools)
        ],
    )


INTERVIEW = calls(("RequestInterview", ASK))
REGISTER = calls(("register_supplier", SUPPLIER))


def last_result(messages) -> dict:
    return json.loads(messages[-1].content)


async def pause(new_process, model, *then) -> None:
    model.replies = [INTERVIEW, *then]
    async with new_process() as runner:
        result = await runner.start("Register Acme")
    assert result["url"] == "https://form.example/101"


async def test_waits_for_the_person_and_registers(new_process, model, inputlayer):
    await pause(new_process, model, REGISTER, "Acme is registered.")
    created = dict(inputlayer.created[0])
    assert created.pop("client_reference")
    assert created == {
        "title": "Acme",
        "respondent": {"name": "Acme"},
        "questions": [{**QUESTION, "required": True}, {**NOTES, "required": True}],
    }

    # Only a long text is HTML: the address of a short one has to stay whole.
    inputlayer.answer(101, tax_id="Acme <a@b.co>", notes="<p>Tom &amp; Jo</p>")
    async with new_process() as runner:
        assert await runner.waiting() == [101]
        result = await runner.resume(101)
        assert await runner.waiting() == []

    assert result == {"said": "Acme is registered.", "url": None}
    assert last_result(model.requests[1]) == {
        "status": "completed",
        "answers": [
            {"label": "tax_id", "question": "?", "answer": "Acme <a@b.co>"},
            {"label": "notes", "question": "?", "answer": "Tom & Jo"},
        ],
    }
    assert last_result(model.requests[2])["status"] == "registered"
    assert len(inputlayer.created) == 1
    assert inputlayer.calls == ["create", "claim", "finish"]


async def test_does_not_ask_when_nothing_is_missing(new_process, model, inputlayer):
    model.replies = [REGISTER, "Acme is registered."]
    async with new_process() as runner:
        result = await runner.start("Register Acme, tax ID 123, a@b.co")
        assert await runner.waiting() == []
    assert result == {"said": "Acme is registered.", "url": None}
    assert inputlayer.created == []


async def test_resuming_too_early_does_nothing(new_process, model):
    await pause(new_process, model)
    async with new_process() as runner:
        assert await runner.resume(101) is None
        assert await runner.waiting() == [101]


async def test_the_model_fixes_a_refused_interview(new_process, model, inputlayer):
    problem = {"path": "questions[0].label", "fix": "Use snake_case"}
    inputlayer.refusals = [{"error": "invalid_request", "problems": [problem]}]
    await pause(new_process, model, INTERVIEW)
    assert last_result(model.requests[1])["problems"] == [problem]


async def test_the_model_fixes_a_question_of_the_wrong_type(new_process, model):
    wrong = ASK | {"questions": [QUESTION | {"type": "EMAIL"}]}
    model.replies = [calls(("RequestInterview", wrong)), INTERVIEW]
    async with new_process() as runner:
        assert (await runner.start("Register Acme"))["url"]
    assert "EMAIL" in last_result(model.requests[1])["error"]


async def test_does_not_register_in_the_same_step_that_asks(new_process, model):
    model.replies = [calls(("register_supplier", SUPPLIER), ("RequestInterview", ASK))]
    async with new_process() as runner:
        result = await runner.start("Register Acme")
        assert result["url"]
        thread = (await anext(runner.graph.checkpointer.alist(None))).config
        state = await runner.graph.aget_state(
            {"configurable": {"thread_id": thread["configurable"]["thread_id"]}}
        )
    assert "First wait" in last_result(state.values["messages"])["error"]


@pytest.mark.parametrize("status", ["expired", "canceled"])
async def test_the_agent_is_told_that_the_interview_ended_without_answers(
    new_process, model, inputlayer, status
):
    await pause(new_process, model, "Acme did not answer.")
    inputlayer.answer(101, status=status)
    async with new_process() as runner:
        assert (await runner.resume(101))["said"] == "Acme did not answer."
    assert last_result(model.requests[1]) == {"status": status, "answers": []}


async def test_can_ask_a_second_time(new_process, model, inputlayer):
    await pause(new_process, model, INTERVIEW, REGISTER, "Done.")
    inputlayer.answer(101, tax_id="I do not know")
    async with new_process() as runner:
        assert (await runner.resume(101))["url"] == "https://form.example/102"
        assert await runner.waiting() == [102]
        inputlayer.answer(102, tax_id="123")
        assert (await runner.resume(102))["said"] == "Done."


async def test_five_processes_resume_once(new_process, model, inputlayer):
    await pause(new_process, model, REGISTER, "Done.")
    inputlayer.answer(101, tax_id="123")

    async def resume():
        async with new_process() as runner:
            return await runner.resume(101)

    results = await asyncio.gather(
        *(resume() for _ in range(5)), return_exceptions=True
    )

    assert sum(isinstance(r, AlreadyClaimed) for r in results) == 4
    assert model.replies == []


async def test_a_failure_of_the_model_does_not_lose_the_answers(
    new_process, model, inputlayer
):
    await pause(new_process, model, RuntimeError("429"), REGISTER, "Done.")
    inputlayer.answer(101, tax_id="123")
    async with new_process() as runner:
        with pytest.raises(RuntimeError, match="429"):
            await runner.resume(101)
    assert inputlayer.calls[-1] == "release"

    async with new_process() as runner:
        assert await runner.waiting() == [101]
        assert (await runner.resume(101))["said"] == "Done."
        assert await runner.waiting() == []
    assert last_result(model.requests[2])["answers"][0]["answer"] == "123"
    assert len(inputlayer.created) == 1


async def test_a_process_that_dies_before_finish_does_not_repeat_the_work(
    new_process, model, inputlayer, monkeypatch
):
    await pause(new_process, model, REGISTER, "Done.")
    inputlayer.answer(101, tax_id="123")

    async def die(*_):
        raise SystemExit

    async with new_process() as runner:
        monkeypatch.setattr(runner.inputlayer, "finish", die)
        with pytest.raises(SystemExit):
            await runner.resume(101)
    inputlayer.expire_claim(101)

    async with new_process() as runner:
        assert (await runner.resume(101))["said"] == "Done."
    assert inputlayer.calls[-1] == "finish"
    assert model.replies == []


async def test_an_empty_answer_of_the_model_can_be_tried_again(
    new_process, model, inputlayer
):
    await pause(new_process, model, "", REGISTER, "Done.")
    inputlayer.answer(101, tax_id="123")
    async with new_process() as runner:
        with pytest.raises(RuntimeError, match="empty"):
            await runner.resume(101)
        assert (await runner.resume(101))["said"] == "Done."


async def test_one_failure_does_not_stop_the_other_runs(
    new_process, model, inputlayer, monkeypatch, capsys
):
    model.replies = [INTERVIEW, INTERVIEW]
    async with new_process() as runner:
        await runner.start("Register Acme")
        await runner.start("Register Beta")
        inputlayer.answer(101, tax_id="1")
        inputlayer.answer(102, tax_id="2")
        model.replies = [RuntimeError("503"), "Beta done.", "Acme done."]
        monkeypatch.setattr("app.main.POLL_SECONDS", 0)
        await watch(runner)
    assert "Beta done." in (shown := capsys.readouterr().out)
    assert "Acme done." in shown


async def test_a_run_of_another_database_is_released(new_process, inputlayer):
    await inputlayer.client().create_interview(
        title="?", questions=[QUESTION], client_reference="other"
    )
    inputlayer.answer(101, tax_id="1")
    async with new_process() as runner:
        with pytest.raises(LookupError, match="other"):
            await runner.resume(101)
    assert inputlayer.calls[-1] == "release"


async def test_shows_the_second_link_even_when_finish_fails(
    new_process, model, inputlayer, monkeypatch
):
    await pause(new_process, model, INTERVIEW)
    inputlayer.answer(101, tax_id="?")

    async def busy(*_):
        raise RateLimited(60)

    async with new_process() as runner:
        monkeypatch.setattr(runner.inputlayer, "finish", busy)
        assert (await runner.resume(101))["url"] == "https://form.example/102"


@pytest.mark.parametrize("status", [429, 502])
async def test_a_short_failure_of_the_server_can_be_tried_again(inputlayer, status):
    transport = httpx.MockTransport(lambda _: httpx.Response(status))
    with pytest.raises(RateLimited):
        await InputLayerClient(transport=transport).claim(101)


async def test_an_interview_of_another_agent_is_refused(
    new_process, inputlayer, monkeypatch
):
    monkeypatch.setattr(inputlayer, "_claim", lambda id: {"error": "not_found"})
    async with new_process() as runner:
        with pytest.raises(InterviewRefused, match="not_found"):
            await runner.resume(999)
