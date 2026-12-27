# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

## Commands

There is no root project: `supplier-registration` and `renovation-quote` each have their own
`pyproject.toml`, `uv.lock` and `.env`. Run these inside one of them:

```bash
uv run --all-extras pytest -q                              # all tests: fakes, no keys, no cost
uv run --all-extras pytest tests/unit/test_flow.py -k name # one test
uv run --all-extras ruff check .
uv run --all-extras ruff format .
```

`--all-extras` matters in `supplier-registration`: FastAPI, which the webhook tests need, is in
the `webhook` extra.

From the root, `./check_copies.sh` compares `app/inputlayer.py`, `app/webhook.py` and
`tests/unit/test_webhook.py` between the two demos.

Running the apps (this uses real keys and can create real interviews):

- `supplier-registration`: `uv run python -m app.main start "..."`, then `watch`, or `serve`
  for the webhook.
- `renovation-quote`: `uv run python -m app.server` (port 8000, or `PORT`).

## Architecture

Both demos have the same core: a LangGraph graph creates an InputLayer interview, stops at
`interrupt()` with its state in SQLite, and is resumed later, possibly by another process.

The cycle crosses `graph.py` (`agent.py` in the supplier demo), `runner.py` and
`inputlayer.py`:

1. A node creates the interview with `client_reference` = the LangGraph `thread_id`.
2. A **separate** node calls `interrupt()`. LangGraph runs a paused node again from its first
   line, so creating the interview there would send it twice. Keep the two nodes apart.
3. The runner calls `claim`, which gives the answers to one process only, and resumes with
   `Command(resume={pause.id: answers})`. Always use the id of the pause: the renovation graph
   can have two at once.
4. `finish` closes the claim. `release` gives it back when the answers were not saved. A claim
   lasts 15 minutes, so runs are cut at 14 (`RUN_SECONDS`).
5. Runs use `durability="sync"`. A thread with `state.next` and no interrupts failed halfway,
   and goes on with `ainvoke(None)`.

`InterviewRefused` means that the call itself is wrong or not allowed. In the supplier demo the
model gets the payload and fixes its questions. In the renovation demo it is a final failure,
until Retry. `RateLimited` means wait and try again.

### Only in renovation-quote

- Interviews and results are stored by versioned keys (`technical-v2`, from `_key`), so an old
  approval never counts for a new version. `revise` increases the version. In it, the manager
  reads the comment of the reviewer or the customer, and decides which specialists work again
  and which one is missing. What is marked in the form is only a hint.
- The joins are different on purpose. Each specialist has its own edge to the next node,
  because an edge from the whole list would wait forever for those with no work. The two
  reviews use one list edge, because both are required.
- State fields that parallel nodes write need a reducer (`merge`, or `operator.add` for `log`).
- `QuoteRunner` has an in-memory lock for each thread, so there can be only one server process.
- Models propose numbers, and only `calculator.py` does math, with `Decimal`. Money is stored
  as strings.
- `proposal.py` is the only source of the proposal text, for the page and the interview. Text
  from people and models goes through `text()`, and HTML is off.
- `interviews.py` both builds the questions and reads the answers. Change the labels in both
  places.
- `view.py` builds the page from the LangGraph state history and depends on node names. When
  you rename or add a node, check `EACH_VERSION` and `app/web/app.js`.
- The demo must never charge real money: `_open` discards a payment that InputLayer does not
  mark as a test.

### Tests

`tests/unit/fakes.py` has the simulated InputLayer, behind an `httpx` transport, and the
scripted model or agents. The `new_process` fixture in `renovation-quote` builds everything
again from the database file, to test a restart.
