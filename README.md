# Human-in-the-loop (HITL) AI agents with LangGraph and InputLayer

**Two human-in-the-loop use cases in Python that you can run:** an agent that collects missing
data from a supplier, and a multi-agent approval workflow for a renovation quote. The agents run
on LangGraph. With InputLayer, they ask a person for information in a dynamic form, for photos,
an approval or a payment. They wait for minutes or days, and go on from where they stopped.

AI agents are leaving the chat. They register suppliers, prepare quotes and talk to real
customers. The more work and roles they take on in the real world, the more often they need a
person: a customer who knows a detail, a manager who has to approve, a buyer who has to pay. We
believe that human in the loop will become a normal part of everyday life with agents. This
repository explores it with two use cases, and shows how to build it in code.

## InputLayer: how an agent talks to people

[InputLayer](https://input-layer.com) is the layer between the agent and people. Through an MCP
server, the agent creates an interview, an online form that it writes for that person, and gets
a link. The person opens the link in the browser, without an account, and the agent receives
structured answers. In the same interview, an agent can:

- **Collect data**: text, numbers, dates, choices, files and photos.
- **Ask the right questions**, as a dynamic form: each answer can open or hide the next
  questions, and what the agent already knows comes filled in.
- **Explain its work**: what it did, the context, and why it needs an answer.
- **Request an approval or a decision**, with the reason.
- **Request a payment**, as the last step.

[LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) does the other half: it
pauses the graph with `interrupt()`, saves the state with a checkpointer, and resumes it later.

```mermaid
sequenceDiagram
    participant G as LangGraph
    participant I as InputLayer
    actor P as Person
    G->>I: Create the interview, with the id of the thread
    I-->>G: Link
    G->>G: interrupt() pauses, the state is saved, and the agent does not run
    G-->>P: You deliver the link
    P->>I: Answers, hours or days later
    G->>I: Claim the interview
    I-->>G: Answers and the id of the thread, for one process only
    G->>G: Command(resume=answers), from where it stopped
```

## The two use cases

| Demo | People | Agents | What it shows |
|---|---|---|---|
| [`supplier-registration`](supplier-registration/README.md) | 1 | 1 | **Start here.** Collect missing data with a tool call, pause and resume |
| [`renovation-quote`](renovation-quote/README.md) | 3 | 4 | Dynamic form, photos, two approvals in parallel, and a test payment |

### 1. Supplier registration: the agent asks for the missing data

The simplest case. A supplier has to be registered, but some data is missing. The agent notices
it, writes the questions, creates an interview and stops. You give the link to the supplier.
When they answer, another process resumes the agent, and it finishes the registration.
The registration is simulated: your supplier database goes there.

### 2. Renovation quote: a multi-agent workflow with two approvers

This one is closer to real life. A customer describes a problem at home and asks for a
service. From there:

1. **Specialist agents collect the details.** A manager agent finds who is needed: the
   plumber, the electrician or the painter. Each one writes its key questions.
   The customer gets one interview with all of them, and a place to send photos of each problem.
2. **The agents prepare the quote**, and code does the math.
3. **Two people review it at the same time**, one the technical part and the other the
   commercial part. The proposal is blocked until both approve the same version. If one asks for
   changes, only the affected specialists work again, and both people review the new version.
4. **The customer decides.** They read the proposal in the interview, and accept it and pay the
   deposit, ask for a change, or decline. No money moves: the payment screen is in test mode, or
   a message takes its place if your workspace has no test payments.

**Multiple respondents.** InputLayer can also send one request to several people, with an
interview for each one (`interviews`). It finishes when everyone has answered. This demo creates
one request for each reviewer instead, so that the graph saves each approval as soon as it
arrives.

![The page of the renovation demo. The title says: Sarah answered. Waiting for Michael. The proposal is blocked until then. On the left, each step of the four agents and the three people. On the right, the inbox, with the interview of Michael to open.](images/waiting-for-michael.png)

*A real run of `renovation-quote`. Sarah and Michael review at the same time, and the proposal
waits for both.*

## Find what you need in the code

| You want to | Where to look |
|---|---|
| Pause and resume a LangGraph agent with `interrupt()` and `Command(resume=...)` | [`supplier-registration/app/agent.py`](supplier-registration/app/agent.py), [`runner.py`](supplier-registration/app/runner.py) |
| Let the LLM decide when to ask a person, with a tool call | [`supplier-registration/app/agent.py`](supplier-registration/app/agent.py), [`tools.py`](supplier-registration/app/tools.py) |
| Collect information with a dynamic form: questions that agents write, conditional questions, answers already filled in | [`renovation-quote/app/interviews.py`](renovation-quote/app/interviews.py) |
| Receive photos from a customer and give them to a multimodal model | [`renovation-quote/app/photos.py`](renovation-quote/app/photos.py), [`agents.py`](renovation-quote/app/agents.py) |
| Build an approval workflow with several approvers in parallel | [`renovation-quote/app/graph.py`](renovation-quote/app/graph.py) |
| Coordinate a multi-agent system, with specialists in parallel | [`renovation-quote/app/graph.py`](renovation-quote/app/graph.py) |
| Request a payment inside an agent workflow | [`renovation-quote/app/interviews.py`](renovation-quote/app/interviews.py) |
| Run a long-running agent that survives a restart, with a checkpointer | [`renovation-quote/app/runner.py`](renovation-quote/app/runner.py) |
| Resume an agent from a signed webhook | [`supplier-registration/app/webhook.py`](supplier-registration/app/webhook.py) |
| Call an MCP server over plain HTTP, without a client library | [`supplier-registration/app/inputlayer.py`](supplier-registration/app/inputlayer.py) |

Built with Python, LangGraph, LangChain, FastAPI and SQLite. The model is Gemini, or Claude if
you prefer.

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
