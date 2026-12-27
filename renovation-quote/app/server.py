"""The page, and the few calls that it needs. Run: uv run python -m app.server"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.interviews import sandbox_payment
from app.runner import MAX_FAILURES, QuoteRunner, open_runner
from app.view import view
from app.webhook import webhook_router

WEB = Path(__file__).parent / "web"
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
LongText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]


class NewRequest(BaseModel):
    name: Text
    email: Text
    location: Text
    description: LongText


def create_app(open_runner: Any = open_runner) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_runner() as runner:
            app.state.runner = runner
            polling = asyncio.create_task(runner.poll())
            yield
            polling.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    # Another site that points its name to this computer cannot use this server.
    hosts = os.getenv("ALLOWED_HOSTS") or "localhost,127.0.0.1"
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts.split(","))

    def find(request: Request, thread_id: str) -> QuoteRunner:
        runner = request.app.state.runner
        if thread_id not in runner.requests:
            raise HTTPException(status_code=404)
        return runner

    @app.get("/")
    async def page() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/api/requests")
    async def requests(request: Request) -> dict[str, Any]:
        numbers = request.app.state.runner.requests
        listed = [{"id": t, "number": n} for t, n in reversed(numbers.items())]
        return {"sandbox_payment": sandbox_payment(), "requests": listed}

    @app.post("/api/requests", status_code=201)
    async def start(request: Request, new: NewRequest) -> dict[str, str]:
        return {"id": request.app.state.runner.start(new.model_dump())}

    @app.get("/api/requests/{thread_id}")
    async def show(
        request: Request, thread_id: str, now: bool = False
    ) -> dict[str, Any]:
        runner = find(request, thread_id)
        runner.opened(thread_id, now)
        count, message = runner.failures.get(thread_id, (0, ""))
        return view(
            await runner.history(thread_id),
            running=thread_id in runner.running,
            failure=message if count >= MAX_FAILURES else None,
        )

    @app.post("/api/requests/{thread_id}/retry", status_code=202)
    async def retry(request: Request, thread_id: str) -> None:
        find(request, thread_id).retry(thread_id)

    async def resume(interview_id: int) -> None:
        await app.state.runner.resume(interview_id)

    app.include_router(webhook_router(resume))
    app.mount("/web", StaticFiles(directory=WEB), name="web")
    return app


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.WARNING)
    port = int(os.getenv("PORT", "8000"))
    print(f"Open http://localhost:{port}", flush=True)
    uvicorn.run(create_app(), port=port, log_level="warning")
