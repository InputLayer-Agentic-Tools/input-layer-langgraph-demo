import asyncio
import re

import httpx
import pytest
from test_flow import ALL, COMMERCIAL, JOHN, TECHNICAL

from app.interviews import ACCEPT, APPROVE
from app.server import WEB, create_app


@pytest.fixture
async def http(new_process):
    app = create_app(new_process)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost") as client,
    ):
        client.runner = app.state.runner
        yield client


async def show(http, request_id: str) -> dict:
    """The page as it is after everything that can run now."""
    await asyncio.gather(*http.runner._tasks)
    await http.runner.check(request_id)
    return (await http.get(f"/api/requests/{request_id}")).json()


async def test_the_page_follows_the_request(http, inputlayer):
    request_id = (await http.post("/api/requests", json=JOHN)).json()["id"]
    page = await show(http, request_id)
    assert (page["status"], page["headline"]) == ("waiting", "Waiting for John.")
    assert page["nodes"]["wait_details"] == "waiting"
    first, *later = page["inbox"]
    assert (first["status"], first["url"]) == ("pending", "https://form.example/101")
    assert [m["status"] for m in later] == ["not sent"] * 3

    wanted = {f"include_{s}": s != "painting" for s in ALL}
    required = {"plumbing_1": True, "plumbing_2": "x", "plumbing_3": 1}
    required |= {"electrical_1": True, "electrical_2": "x", "electrical_3": 1}
    inputlayer.answer(101, area_m2=6, home_type="House", **wanted, **required)
    page = await show(http, request_id)
    assert page["headline"] == "Waiting for Sarah and Michael."
    assert page["nodes"]["estimate_painter"] == "out"
    assert page["nodes"]["estimate_plumber"] == "done"
    assert {
        "question": "What is the approximate size of the room, in square meters?",
        "answer": "6",
    } in page["inbox"][0]["answers"]

    ids = {m["key"]: int(m["url"][-3:]) for m in page["inbox"] if m.get("url")}
    inputlayer.answer(ids["technical-v1"], decision=APPROVE, **TECHNICAL)
    page = await show(http, request_id)
    assert page["headline"].startswith("Sarah answered. Waiting for Michael.")
    assert page["nodes"]["wait_technical"] == "done"
    assert page["nodes"]["wait_commercial"] == "waiting"
    assert "evaluate" not in page["nodes"]
    statuses = {m["to"] + m["subject"]: m["status"] for m in page["inbox"]}
    assert statuses["SarahTechnical review, version 1"] == "answered"
    assert page["proposal"] is None

    inputlayer.answer(ids["commercial-v1"], decision=APPROVE, **COMMERCIAL)
    page = await show(http, request_id)
    assert "$1,160" in page["proposal"]
    inputlayer.answer(104, decision=ACCEPT)
    page = await show(http, request_id)
    assert page["status"] == "contracted"
    assert page["nodes"]["contracted"] == "done"


async def test_a_failure_shows_the_reason_and_can_be_retried(http, inputlayer):
    inputlayer.refusals = [{"error": "monthly_limit_reached"}]
    request_id = (await http.post("/api/requests", json=JOHN)).json()["id"]
    page = await show(http, request_id)
    assert page["status"] == "failed"
    assert "monthly_limit_reached" in page["failure"]
    assert page["nodes"]["open_details"] == "failed"
    assert (await http.post(f"/api/requests/{request_id}/retry")).status_code == 202
    assert (await show(http, request_id))["status"] == "waiting"


async def test_refuses_what_it_does_not_know(http):
    assert (await http.get("/api/requests/other")).status_code == 404
    assert (
        await http.post("/api/requests", json=JOHN | {"name": " "})
    ).status_code == 422
    other_site = {"Host": "evil.example"}
    assert (await http.get("/api/requests", headers=other_site)).status_code == 400


async def test_the_page_draws_every_node_of_the_graph(http):
    nodes = set(http.runner.graph.get_graph().nodes) - {"__start__", "__end__"}
    script = (WEB / "app.js").read_text()
    drawing = script[script.index("const STEPS") : script.index("const LABELS")]
    drawn = set(re.findall(r'"([a-z]+(?:_[a-z]+)*)"', drawing)) - {"customer"}
    assert drawn == nodes
