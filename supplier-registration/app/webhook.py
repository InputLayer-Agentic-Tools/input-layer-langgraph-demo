"""Receives the InputLayer webhook, for an agent that has a public https address.

InputLayer does not wait for long, so the reply goes out before the agent runs. The notice
has no answers: they are read with the API key.
"""

import hashlib
import hmac
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

logger = logging.getLogger(__name__)

MAX_AGE_SECONDS = 5 * 60


def verify(secret: str, timestamp: str, signature: str, body: bytes) -> bool:
    if not secret or not timestamp.isascii() or not timestamp.isdigit():
        return False
    if abs(time.time() - int(timestamp)) > MAX_AGE_SECONDS:
        return False
    signed = timestamp.encode() + b"." + body
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={digest}".encode(), signature.encode())


def webhook_router(resume: Callable[[int], Awaitable[Any]]) -> APIRouter:
    router = APIRouter()

    @router.post("/inputlayer-webhook")
    async def receive(request: Request, background: BackgroundTasks) -> dict:
        body = await request.body()
        valid = verify(
            os.getenv("INPUTLAYER_WEBHOOK_SECRET", ""),
            request.headers.get("X-InputLayer-Timestamp", ""),
            request.headers.get("X-InputLayer-Signature", ""),
            body,
        )
        if not valid:
            raise HTTPException(status_code=401, detail="Invalid signature")
        interview_id = int((await request.json())["data"]["interview_request_id"])
        background.add_task(_resume, resume, interview_id)
        return {}

    return router


async def _resume(resume: Callable[[int], Awaitable[Any]], interview_id: int) -> None:
    try:
        await resume(interview_id)
    except Exception:
        # The interview can be claimed again: `python -m app.main watch` recovers it.
        logger.exception("Interview %s: the agent was not resumed", interview_id)
