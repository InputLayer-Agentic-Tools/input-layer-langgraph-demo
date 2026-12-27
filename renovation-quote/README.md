# Renovation quote

A customer describes a problem at home. Four agents prepare a quote, and three people decide:
the customer, a technical reviewer and a commercial reviewer. **The proposal only goes out
after both reviewers approve the same version**, in any order, hours or days apart.

```mermaid
flowchart TD
    triage[Manager: which services?] --> ask[Plumber, electrician and painter write questions]
    ask --> details([John chooses services, gives details and photos])
    details --> estimate[Plumber, electrician and painter estimate]
    estimate --> calculate[Calculator adds it up]
    calculate --> technical([Sarah: technical review])
    calculate --> commercial([Michael: commercial review])
    technical --> evaluate{Both answered}
    commercial --> evaluate
    evaluate -->|changes| revise[Only the affected specialists]
    revise --> estimate
    evaluate -->|two approvals| consolidate[Manager: does it fit together?]
    consolidate -->|no| revise
    consolidate -->|yes| proposal([John accepts and pays, or not])
    proposal -->|wants a change| revise
    proposal --> done[Contracted or closed]
    evaluate -->|rejected| done
    classDef human fill:#FFE6DA,stroke:#FF6B2C,color:#111111
    class details,technical,commercial,proposal human
```

## Run it

You need [uv](https://docs.astral.sh/uv/) and two keys: of an InputLayer agent
([sign in](https://input-layer.com), then **Agents** → **Add agent**; the key is shown only
once) and of [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/InputLayer-Agentic-Tools/input-layer-langgraph-demo
cd input-layer-langgraph-demo/renovation-quote
cp .env.example .env   # fill in the two keys
uv run python -m app.server
```

Open http://localhost:8000 and send the example. You play the three people: each interview
opens in a new tab, and the page follows the agents.

> Each request creates **four real interviews**, which count in the monthly limit of your
> plan. A new version adds two, or three when the customer asks for it.

### Try to break it

- **Answer as Michael first.** The proposal stays blocked until Sarah answers.
- **Leave the painting out.** Its questions disappear, and the painter does nothing.
- **As Michael, ask to take the LED spots out.** Only the electrician works again, and both
  reviewers get version 2. The approval of version 1 does not count.
- **As Michael, say that something is charged twice, and approve anyway.** The interview asks
  why, and the reason stays in "What happened".
- **Stop the server with Ctrl+C while somebody has to answer.** Answer, start it again, and it
  goes on.

## How it works

| What it needs | How it is done |
|---|---|
| Specialists at the same time | One node for each, and a join that only waits for the ones that have work |
| Wait for two people | Two nodes with `interrupt()`, and an edge that needs both |
| Resume the right pause | `Command(resume={interrupt_id: answers})`, with the id of the pause |
| Two answers at once | InputLayer gives each interview to one process (`claim`), and a lock resumes each request one at a time |
| An old approval | The key of each interview has the version: `technical-v2` |
| A step that fails | LangGraph goes on from the last step that worked. After 3 failures the page shows why, with **Retry** |

**The model proposes, and code does the math.** The specialists return items, quantities,
prices and hours. [`calculator.py`](app/calculator.py) adds them. Prices are illustrative.

**The interviews change with the answers.** Each service opens its questions only if the
customer wants it (`show_if`). What the customer already wrote is filled in
(`initial_value`), and photos go to the specialist of that part.

**The proposal has one source.** [`proposal.py`](app/proposal.py) writes Markdown. The page
shows all of it, and the last interview shows it in parts, before the decision.

| File | What it has |
|---|---|
| [`app/graph.py`](app/graph.py) | The whole process |
| [`app/agents.py`](app/agents.py) | What each agent is told, and what it returns |
| [`app/interviews.py`](app/interviews.py) | The four interviews, and how the answers are read |
| [`app/runner.py`](app/runner.py) | Start, claim, resume and recover |
| [`app/view.py`](app/view.py), [`app/web/`](app/web) | The page |

## The deposit

With `SANDBOX_PAYMENT=true`, the default, the last step of the proposal is the payment screen
of InputLayer, in test mode. Pay with the test card of Stripe: `4242 4242 4242 4242`, any
future date and any security code.

If your workspace has no test payments, or with `false`, a message with the amount takes the
place of that screen, and finishing the interview confirms the deposit. In a workspace that
charges real money, the demo discards the first proposal interview and creates another one
without the payment.

**It never charges real money**: it only shows the link of a payment that InputLayer says is a
test.

## Before you use it for real

- The page has no login: whoever opens it sees every request. The link of an interview is the
  only thing that identifies the person who answers.
- The page asks InputLayer for news every 10 seconds, only for the open request. With a public
  https address, register `https://<your address>/inputlayer-webhook` in your agent, and put
  the secret and the host name in `.env` (`INPUTLAYER_WEBHOOK_SECRET`, `ALLOWED_HOSTS`).
- Use one server process: the lock is in memory. For more, use Postgres and a shared lock.
- If the process dies right after it creates an interview, the step runs again and creates
  another one. The older one stays open, and its answers are ignored.

## Tests

They use scripted agents and a simulated InputLayer, so they need no key.

```bash
uv run pytest
```
