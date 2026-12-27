import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi import FastAPI

from app.webhook import webhook_router

SECRET = "whsec_test"
BODY = json.dumps(
    {"event": "interview_request.completed", "data": {"interview_request_id": 101}}
).encode()


def headers(secret: str = SECRET, age: int = 0, body: bytes = BODY) -> dict[str, str]:
    timestamp = str(int(time.time()) - age)
    signed = timestamp.encode() + b"." + body
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return {
        "X-InputLayer-Timestamp": timestamp,
        "X-InputLayer-Signature": f"sha256={digest}",
    }


@pytest.fixture
def resumed() -> list[int]:
    return []


@pytest.fixture
def http(resumed, monkeypatch) -> httpx.AsyncClient:
    monkeypatch.setenv("INPUTLAYER_WEBHOOK_SECRET", SECRET)

    async def resume(interview_id: int) -> None:
        resumed.append(interview_id)
        if len(resumed) > 1:
            raise RuntimeError("the agent failed")

    app = FastAPI()
    app.include_router(webhook_router(resume))
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def post(http: httpx.AsyncClient, **signature) -> int:
    response = await http.post(
        "/inputlayer-webhook", content=BODY, headers=headers(**signature)
    )
    return response.status_code


async def test_a_signed_notice_resumes_the_agent(http, resumed):
    assert await post(http) == 200
    assert resumed == [101]


async def test_a_failure_of_the_agent_does_not_reach_inputlayer(http, resumed):
    assert [await post(http), await post(http)] == [200, 200]
    assert resumed == [101, 101]


@pytest.mark.parametrize(
    "wrong", [{"secret": "other"}, {"age": 301}, {"body": b"{}"}], ids=str
)
async def test_refuses_a_wrong_or_old_signature(http, resumed, wrong):
    assert await post(http, **wrong) == 401
    assert resumed == []


async def test_refuses_everything_without_a_secret(http, resumed, monkeypatch):
    monkeypatch.setenv("INPUTLAYER_WEBHOOK_SECRET", "")
    assert await post(http, secret="") == 401
    assert resumed == []
