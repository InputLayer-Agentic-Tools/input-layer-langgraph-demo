---
name: run-demos
description: Runs the demos of this repository for the user, the supplier registration (one person) or the renovation quote (three people, with a page), from the setup to the result. The user only fills in two keys and answers the interviews. Use it whenever someone wants to run, try, test, see or set up one of these demos or "the InputLayer demo", asks how to start with this repository, or is stuck in any step.
---

# Run the demos

You run the commands, and the person watches the agents pause and come back. They only create
the keys and answer the interviews. Talk in their language, in short messages. Do not ask them
to type a command that you can run.

If they did not say which demo, suggest `supplier-registration` first: it takes two minutes.
The `README.md` of each demo explains its design. The commands start at the root of the
repository.

## What needs care

- **Keys stay with the person.** They write them in `.env`, in their editor. Do not read or
  print that file, and do not ask for a key in the chat. `keys.sh` says which ones are filled.
- **Each interview is real** and counts in the monthly limit of their InputLayer plan: one for
  the supplier, or more if the agent asks again; four for the renovation, and two or three more
  for each new version. Say it, and wait for a yes before each run.
- **The answers are theirs.** Do not answer an interview yourself unless they ask.

## 1. Prepare

```bash
uv --version
.claude/skills/run-demos/scripts/keys.sh supplier-registration
(cd supplier-registration && uv run --all-extras pytest -q)
```

For the other demo, write `renovation-quote` in the last two lines. Without `uv`, point to
https://docs.astral.sh/uv/ and offer to install it. The tests show that the code runs here, not
that the keys work.

If a key is empty, open `.env` in their editor (`open -t` on macOS, `xdg-open` on Linux,
`notepad` on Windows) and give its full path. Each value goes right after the `=`.

- `INPUTLAYER_API_KEY`: sign in at https://input-layer.com, then **Agents** → **Add agent**.
  The key is shown once.
- `GEMINI_API_KEY`: https://aistudio.google.com/apikey
- To use Claude instead of Gemini, they fill in `MODEL` and `ANTHROPIC_API_KEY`, as `.env.example`
  shows. The test command above already installs what it needs.

Wait for them to say that they saved the file, and check again.

## 2. Supplier registration

```bash
(cd supplier-registration && uv run python -m app.main start "Register Acme as a supplier")
```

Keep that text as it is. Give them the link, and say that they now play the supplier, Acme: the
agent asks for what is missing, usually the tax ID and an e-mail for purchase orders, and they can
invent both. Point out that the process ended: nothing runs during the wait.

The program prints the next command, but you run it, not them. Start it in the background, so
that they do not have to come back and tell you:

```bash
(cd supplier-registration && uv run python -m app.main watch)
```

Read its output while it runs. If you cannot follow a background command, ask them to tell you
when they have answered, and only then run it.

- **The agent asks again:** it prints a new link and keeps waiting. Give them that link.
- **The supplier is registered:** it prints the final message of the agent. Pass it on, and say
  that another process continued from where the first one stopped.
- **The interview expired or was canceled:** the agent says so and registers nothing. Offer a new run.

It ends when no interview of this database is waiting, also from older runs.

## 3. Renovation quote

Run it in the background, and open http://localhost:8000 in their browser:

```bash
(cd renovation-quote && uv run python -m app.server)
```

`PORT=8001` changes the port. They send the example and play the three people, and the page
gives each link. Suggest this path, which shows the most and creates six interviews:

1. As John, choose the three services. A photo is welcome: wait until it is uploaded before you
   go on, or it is lost.
2. As Sarah, approve. The page says that the proposal is blocked until Michael answers.
3. As Michael, ask for changes in **Electrical work**: "John already bought the LED spots. Take them
   out and keep the labor". Only the electrician works again, and both get version 2.
4. As Sarah and Michael, approve version 2.
5. As John, accept. If the payment screen appears, it is in test mode: the card is
   `4242 4242 4242 4242`, with any future date and any security code. Without test payments in
   their workspace, a message takes its place. No money moves in either case.

The final check of the manager can send the quote back by itself, at most twice. Each time adds
a version and two interviews. It is not an error: "What happened" says why. If the parts still
do not fit together after that, the request closes.

An answer appears in the page in about 10 seconds, or at once when they come back to its tab.
Stop the server when they finish. The requests stay in `renovation-quote/data`.

## When something fails

| What appears | What it is |
|---|---|
| `API key required for Gemini` | `GEMINI_API_KEY` is empty |
| `Set INPUTLAYER_API_KEY in .env` | The key is empty |
| 401 from InputLayer | Wrong key. They create another in the agent's **API key** page. Restart the server after they save it: the request goes on |
| `API_KEY_INVALID` from Gemini | Wrong key, or one of another Google product. Restart the server after they save the new one |
| 429 from Gemini | The free limit of AI Studio. Wait a minute. If `start` failed before it gave a link, run it again: no interview was created. Later, use `watch` or **Retry**: the answers are safe |
| `monthly_limit_reached` | InputLayer limits interviews by month. **Usage** shows it. In the supplier demo, the agent says it in its own words and gives no link |
| `left to another process` | Another `watch` is resuming that interview. This is the protection working |
| `address already in use` | Another program uses the port. Use `PORT` |

If the cause is in the code, show it to the person before you change anything.
