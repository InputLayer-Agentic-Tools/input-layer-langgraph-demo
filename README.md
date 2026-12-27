# InputLayer + LangGraph: agents that wait for a person

Sometimes an agent needs information that only a person has. That person is not in the
chat, and may take days to answer.

[LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) knows how to pause a
graph and resume it later. It does not reach the person, show the questions, or keep a
deadline. [InputLayer](https://input-layer.com) does: your agent sends the questions, gets a
link, and receives structured answers.

| Demo | What it shows |
|---|---|
| [`supplier-registration`](supplier-registration/README.md) | One agent, one person. The model notices that something is missing, asks, stops, and goes on days later |

You need [uv](https://docs.astral.sh/uv/), the key of an InputLayer agent, and a
[Google AI Studio key](https://aistudio.google.com/apikey).

> There is no sandbox. Each run creates a real interview, which counts in the monthly limit
> of your plan. The tests use fakes and cost nothing: `uv run --all-extras pytest`.

Do you use Google ADK? See
[input-layer-adk-demo](https://github.com/InputLayer-Agentic-Tools/input-layer-adk-demo).

## License

[Apache 2.0](LICENSE)
