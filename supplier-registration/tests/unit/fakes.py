"""A scripted model and a fake InputLayer: the tests need no key and cost nothing."""

import json
from typing import Any

import httpx
from langchain.messages import AIMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from app.inputlayer import InputLayerClient


class ScriptedModel(BaseChatModel):
    replies: list[Any]
    requests: list[Any] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> ChatResult:
        self.requests.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        message = AIMessage(reply) if isinstance(reply, str) else reply
        # A new copy: LangGraph gives an id to the message that it saves.
        message = message.model_copy(deep=True)
        return ChatResult(generations=[ChatGeneration(message=message)])


class FakeInputLayer:
    """Answers the MCP tools over HTTP with the rules of the server."""

    def __init__(self):
        self.created: list[dict] = []
        self.interviews: dict[int, dict] = {}
        self.refusals: list[dict] = []
        self.calls: list[str] = []

    def client(self) -> InputLayerClient:
        return InputLayerClient(transport=httpx.MockTransport(self._handle))

    def answer(
        self, interview_id: int, status: str = "completed", **answers: Any
    ) -> None:
        types = {
            q["label"]: q["type"] for q in self.created[interview_id - 101]["questions"]
        }
        found = [
            {
                "label": label,
                "type": types[label],
                "answer": value,
                "text": str(value),
                "question": "?",
            }
            for label, value in answers.items()
        ]
        self.interviews[interview_id] |= {"status": status, "answers": found}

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
        self.created.append(arguments)
        interview_id = 100 + len(self.created)
        self.interviews[interview_id] = {
            "status": "pending",
            "client_reference": arguments["client_reference"],
            "code": None,
            "attempt": 0,
            "finished": False,
        }
        url = f"https://form.example/{interview_id}"
        return {"id": interview_id, "interview_url": url}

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
        shown = {k: interview[k] for k in ("status", "client_reference", "answers")}
        return {"id": id, "claimed": True, "claim_code": interview["code"], **shown}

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
