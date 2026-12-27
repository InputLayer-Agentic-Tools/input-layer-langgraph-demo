"""Runs the demo from the terminal.

start: runs the agent until it pauses, prints the link of the interview and exits.
watch: waits for the answers and resumes the agent, in a new process.
serve: does the same as watch, but InputLayer calls it. Needs a public https address.
"""

import argparse
import asyncio
import contextlib
import logging
import sys

from dotenv import load_dotenv

from app.inputlayer import InterviewRefused, RateLimited
from app.runner import AgentRunner, AlreadyClaimed, open_runner

POLL_SECONDS = 15


def show(result: dict) -> None:
    if result["url"]:
        print(f"\nPaused. The answer is given here:\n{result['url']}")
    else:
        print(f"\n{result['said']}")


async def watch(runner: AgentRunner) -> None:
    print(f"Checking every {POLL_SECONDS} s. Ctrl+C stops.")
    while waiting := await runner.waiting():
        pause = POLL_SECONDS
        for interview_id in waiting:
            try:
                result = await runner.resume(interview_id)
            except AlreadyClaimed as error:
                print(f"Interview {interview_id}: left to another process ({error}).")
            except InterviewRefused as error:
                print(f"Interview {interview_id}: {error}")
            except RateLimited as error:
                pause = max(pause, error.retry_after)
            except Exception as error:
                # One failure must not stop the other runs.
                print(f"Interview {interview_id}: failed, trying again: {error!r}")
            else:
                if result:
                    show(result)
        if await runner.waiting():
            await asyncio.sleep(pause)
    print("\nNo interview is waiting.")


async def serve(runner: AgentRunner, port: int) -> None:
    import uvicorn
    from fastapi import FastAPI

    from app.webhook import webhook_router

    async def resume(interview_id: int) -> None:
        try:
            result = await runner.resume(interview_id)
        except AlreadyClaimed as error:
            print(f"Interview {interview_id}: nothing to do ({error}).")
        else:
            if result:
                show(result)

    logging.basicConfig(level=logging.INFO)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(webhook_router(resume))
    await uvicorn.Server(uvicorn.Config(app, port=port)).serve()


async def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # also when the output is a file
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start").add_argument("text")
    commands.add_parser("watch")
    commands.add_parser("serve").add_argument("--port", type=int, default=8080)
    arguments = parser.parse_args()

    async with open_runner() as runner:
        if arguments.command == "start":
            result = await runner.start(arguments.text)
            show(result)
            if result["url"]:
                print(
                    "\nThis process ends now. Then run: uv run python -m app.main watch"
                )
        elif arguments.command == "watch":
            await watch(runner)
        else:
            await serve(runner, arguments.port)


if __name__ == "__main__":
    load_dotenv()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
