# InputLayer + LangGraph: agents that wait for people

Sometimes an agent needs information that only a person has. That person is not in the
chat, and may take days to answer.

[LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) knows how to pause a
graph and resume it later. It does not show the questions to a person or keep a deadline.
[InputLayer](https://input-layer.com) does: your agent sends the questions and gets a link,
you deliver the link, and the agent receives structured answers.

```mermaid
sequenceDiagram
    participant G as LangGraph
    participant I as InputLayer
    actor P as Person
    G->>I: Create the interview, with the id of the thread
    I-->>G: Link
    G->>G: interrupt() saves the state, and nothing runs
    G-->>P: You deliver the link
    P->>I: Answers, hours or days later
    G->>I: Claim the interview
    I-->>G: Answers and the id of the thread, for one process only
    G->>G: Command(resume=answers), from where it stopped
```

| Demo | People | What it shows |
|---|---|---|
| [`supplier-registration`](supplier-registration/README.md) | 1 | **Start here.** The model notices that something is missing, asks, stops, and goes on days later |
| [`renovation-quote`](renovation-quote/README.md) | 3 | Four agents and four interviews: conditional questions, photos, two approvals in parallel, new versions, and a proposal to accept. With a page to follow it |

![The page of the renovation demo. The title says: Sarah answered. Waiting for Michael. The proposal is blocked until then. On the left, each step of the four agents and the three people. On the right, the inbox, with the interview of Michael to open.](images/waiting-for-michael.png)

*A real run of `renovation-quote`. Sarah and Michael review at the same time, and the proposal
waits for both.*

## Let a coding agent run it for you

Clone this repository, open it in [Claude Code](https://code.claude.com) and ask:

> Run the supplier demo

or

> Run the renovation demo

It prepares everything and runs the agents. You only fill in two keys, in a file that it does
not read, and answer the interviews. The steps are in a
[skill](.claude/skills/run-demos/SKILL.md), in plain text. Other coding agents find it
through [`AGENTS.md`](AGENTS.md).

> There is no sandbox. Each run creates real interviews, which count in the monthly limit
> of your plan: one or more for the supplier, four or more for the renovation. The tests use fakes
> and cost nothing.

Do you use Google ADK? See
[input-layer-adk-demo](https://github.com/InputLayer-Agentic-Tools/input-layer-adk-demo).

## License

[Apache 2.0](LICENSE)
