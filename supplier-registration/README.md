# Supplier registration

A purchasing agent registers suppliers. If the user gave everything, it registers at once. If
something is missing, it writes the questions and interviews the supplier.

```mermaid
flowchart LR
    start([start]) --> agent
    agent -->|something is missing| create_interview --> wait_for_person --> agent
    agent -->|has everything| register_supplier --> agent
    agent --> finish([end])
    classDef human fill:#FFE6DA,stroke:#FF6B2C,color:#111111
    class wait_for_person human
```

## Run it

You need [uv](https://docs.astral.sh/uv/) and two keys: of an InputLayer agent
([sign in](https://input-layer.com), then **Agents** → **Add agent**; the key is shown only
once) and of [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/InputLayer-Agentic-Tools/input-layer-langgraph-demo
cd input-layer-langgraph-demo/supplier-registration
cp .env.example .env   # fill in the two keys
```

```bash
uv run python -m app.main start "Register Acme as a supplier"
```

The agent prints a link and **the process ends**. In real life you would send this link to
the supplier: InputLayer does not send messages. Open it and answer. Then:

```bash
uv run python -m app.main watch
```

A new process finds the answers, resumes the agent and prints how it went.

```mermaid
sequenceDiagram
    participant S as start
    participant D as SQLite
    participant I as InputLayer
    actor P as Supplier
    participant W as watch
    S->>I: Create the interview
    I-->>S: Link
    S->>D: State of the agent
    Note over S: The process ends
    P->>I: Answers
    W->>I: Claim
    I-->>W: Answers and the thread
    D-->>W: State of the agent
    Note over W: The agent goes on and registers the supplier
    W->>I: Finish
```

### Try to break it

- **Give everything at once**: `start "Register Acme, tax ID 123, orders@acme.com"`. The agent
  does not ask.
- **Answer nonsense.** The model decides whether to ask again, and can accept it: the demo does
  not check the format of a tax ID.
- **Run `watch` in two terminals**, then answer. Only one of them resumes the agent.

## How it works

1. The model calls `RequestInterview`. The node `create_interview` creates the interview. If
   InputLayer refuses a question, the model gets the list of problems and fixes them.
2. `wait_for_person` calls `interrupt()`. LangGraph saves the state in SQLite, and nothing
   runs during the wait.
3. The interview carries a `client_reference` with the thread of the graph. No table of your
   own has to link interviews to threads.
4. `watch` calls `claim_interview_request`. InputLayer gives the answers and a `claim_code` to
   one process only.
5. `Command(resume=...)` returns the answers from `interrupt()`, and the model goes on.
6. `finish_interview_request` closes the work. If the run fails, `release_interview_request`
   lets it be tried again at once. If the process dies, the claim ends in 15 minutes.

**Creating and waiting are two nodes.** LangGraph runs the paused node again, from its first
line, when it resumes. If that node created the interview, the person would get a second one.

| File | What it has |
|---|---|
| [`app/agent.py`](app/agent.py) | The graph and the instruction |
| [`app/tools.py`](app/tools.py) | What the model can ask for |
| [`app/runner.py`](app/runner.py) | Start, claim and resume |
| [`app/inputlayer.py`](app/inputlayer.py) | The calls to InputLayer |
| [`app/webhook.py`](app/webhook.py) | Checks the signature of the webhook |

## With a webhook

With a public https address, InputLayer calls you and nothing has to ask for news. Register
`https://<your address>/inputlayer-webhook` in your agent, put the secret in `.env` (it is shown only once), and run:

```bash
uv run --extra webhook python -m app.main serve
```

The webhook is answered before the agent runs, so InputLayer does not repeat it if the agent
fails. Run `watch` from time to time, for example from a scheduler: it recovers what was
missed, and ends when nothing is waiting.

If the action after the interview must never repeat, such as a payment, also use the id
of the interview as its idempotency key: a process can die right after the action.

## Tests

They use a scripted model and a simulated InputLayer, so they need no key.

```bash
uv run --all-extras pytest
```
